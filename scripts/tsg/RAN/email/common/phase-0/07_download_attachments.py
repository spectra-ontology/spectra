#!/usr/bin/env python3
"""
이메일 첨부 파일 다운로드 (이미지, 문서 등)

모든 메시지의 parts에서 비텍스트 첨부를 다운로드.
data/corpus/tsg/RAN/email/{WG}/source/attachments/{archive_code}/{msg_id}/{filename} 저장.

Usage:
    python3 scripts/tsg/RAN/email/common/phase-0/07_download_attachments.py --wg RAN5
    python3 scripts/tsg/RAN/email/common/phase-0/07_download_attachments.py --wg RAN1 --workers 10
    python3 scripts/tsg/RAN/email/common/phase-0/07_download_attachments.py --wg ALL --workers 10
"""

import json
import re
import time
import threading
import argparse
import requests
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, urlsplit


import sys
from common import WG_LIST_NAMES, source_headers, WORKSPACE_ROOT, parse_archive_code, positive_int, source_path, log_path
# `source` 슬롯은 내용이 같은 파일들이 inode 를 나눠 쓴다. 기존 경로를 쓰기로 열면
# 손대지 않은 형제 이름의 내용까지 함께 바뀌므로, 쓰기 전에 공유를 끊는다.
sys.path.insert(0, str(WORKSPACE_ROOT / "scripts" / "common" / "data-integrity"))
from source_slot import write_bytes_atomic
sys.path.insert(0, str(WORKSPACE_ROOT / "scripts" / "common" / "common"))
from atomic_io import write_json_atomic, write_text_atomic

# Token Bucket rate limiter (12 req/s, burst 20)
_bucket_lock = threading.Lock()
_bucket_tokens = 20.0
_bucket_last = time.time()
BUCKET_RATE = 12.0
BUCKET_CAP = 20.0

# 에러 응답 시그니처
ERROR_SIGNATURES = [
    b'<h1><p class="error">',
    b'Error during command authentication',
    b'unable to initiate communication with LISTSERV',
    b'<h1>Error',
    b'<p>Error:',
    b'Error - invalid parameter',
    b'No output produced',
]


def _acquire_token():
    global _bucket_tokens, _bucket_last
    while True:
        with _bucket_lock:
            now = time.time()
            _bucket_tokens = min(BUCKET_CAP, _bucket_tokens + (now - _bucket_last) * BUCKET_RATE)
            _bucket_last = now
            if _bucket_tokens >= 1.0:
                _bucket_tokens -= 1.0
                return
        time.sleep(0.05)


def download_one(url, out_path, max_retries=3):
    """파일 1개 다운로드. 성공 시 파일 크기, 실패 시 None."""
    try:
        url = checked_attachment_url(url)
    except ValueError:
        return None
    _acquire_token()
    headers = source_headers()
    for attempt in range(max_retries):
        resp = None
        try:
            resp = requests.get(url, headers=headers, timeout=60, allow_redirects=False)
            if 300 <= resp.status_code < 400:
                return None
            if resp.status_code == 429:
                time.sleep(60)
                continue
            if resp.status_code == 503 and attempt < max_retries - 1:
                time.sleep(30 * (attempt + 1))
                continue
            resp.raise_for_status()

            # 응답 내용 검증 — ETSI 에러 페이지 감지
            content = resp.content
            if not content:
                return None
            header_check = content[:100]
            is_error = any(sig in header_check for sig in ERROR_SIGNATURES)
            if is_error:
                # 에러 HTML 뒤에 실제 바이너리가 붙어있는 경우 추출 시도
                # PNG: \x89PNG, JPEG: \xff\xd8, GIF: GIF, ZIP: PK
                for sig, name in [(b'\x89PNG', 'PNG'), (b'\xff\xd8', 'JPEG'),
                                   (b'GIF8', 'GIF'), (b'PK', 'ZIP')]:
                    idx = content.find(sig)
                    if idx > 0:
                        content = content[idx:]
                        break
                else:
                    # 바이너리 시그니처 없으면 진짜 에러
                    if attempt < max_retries - 1:
                        time.sleep(5 * (attempt + 1))
                        continue
                    return None

            out_path.parent.mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(out_path, content)
            return len(content)
        except requests.HTTPError:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            return None
        except Exception:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            return None
        finally:
            if resp is not None:
                resp.close()
    return None


def safe_filename(name):
    """파일명에서 위험 문자 제거."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)
    if len(name) > 200:
        name = name[:200]
    return name if name and name not in {'.', '..'} else 'unnamed'


def clean_attachment_url(url):
    """첨부 다운로드 URL 정제.

    멀티라인 MIME 헤더(파일명에 CR/LF, NBSP, leak된 RFC2047 encoded-word 포함)가
    T=/N= 파라미터에 raw로 전파되면 ETSI가 'invalid parameter' 에러 페이지를 반환한다.
    핵심 파라미터(A3/L/E/P/B)는 보존하되, T=는 MIME 타입만 남기고 N=는 개행/NBSP/
    RFC2047 leak을 정리한다.
    """
    if '?' not in url:
        return url
    base, q = url.split('?', 1)
    out = []
    for p in q.split('&'):
        if '=' not in p:
            out.append(p)
            continue
        k, v = p.split('=', 1)
        if k == 'T':
            # MIME 타입만 유지 (";name=..." 및 "+RFC2047" leak 제거)
            v = v.split(';')[0].split('+')[0]
        elif k == 'N':
            v = v.replace('%A0', '%20').replace('%0A', '').replace('%0D', '')
            v = re.sub(r'%3D%3F.*?%3F%3D', '', v, flags=re.IGNORECASE)
        out.append(f"{k}={v}")
    cleaned = base + '?' + '&'.join(out)
    # raw 제어문자/NBSP 잔여 제거
    cleaned = cleaned.replace('\r', '').replace('\n', '').replace('\xa0', '%20')
    return cleaned


def checked_attachment_url(url):
    """ETSI 첨부 엔드포인트와 단일 A3 신원을 확인합니다."""
    if not isinstance(url, str):
        raise ValueError("첨부 URL은 문자열이어야 합니다")
    cleaned = clean_attachment_url(url)
    parsed = urlsplit(cleaned)
    a3 = parse_qs(parsed.query, keep_blank_values=True).get('A3', [])
    if (parsed.scheme != 'https' or parsed.netloc.lower() != 'list.etsi.org'
            or parsed.path.lower() != '/scripts/wa.exe' or parsed.fragment
            or len(a3) != 1 or not a3[0].strip()):
        raise ValueError("첨부 URL의 ETSI 호스트·A3 신원을 확인할 수 없습니다")
    return cleaned


def checked_attachment_path(attach_dir, archive_code, msg_id, filename):
    """첨부 출력의 상위 경로가 외부 디렉토리로 연결되지 않게 합니다."""
    path = attach_dir / archive_code / msg_id / filename
    current = path
    while current != attach_dir.parent:
        if current.is_symlink():
            raise ValueError(f"첨부 출력은 심볼릭 링크를 사용할 수 없습니다: {current}")
        current = current.parent
    return path


def write_run_reports(log_dir, wg_key, stats, failed_list):
    """이번 실행의 결과로 실패 목록과 통계를 다시 쓴다.

    실패가 없어도 실패 목록을 빈 파일로 덮는다. 실패가 있을 때만 쓰면 앞 실행의 실패 줄이
    남아 이미 받은 첨부가 실패로 읽히고, retry_attachments.sh 가 그 줄 수를 그대로 센다.
    """
    fail_path = log_dir / "07_failed_attachments.jsonl"
    failures = ''.join(json.dumps(item, ensure_ascii=False) + '\n' for item in failed_list)
    write_text_atomic(fail_path, failures)
    if failed_list:
        print(f"  ⚠ 실패 {len(failed_list)}건 → {fail_path}")

    stats_path = log_dir / "07_download_attachments.json"
    stats["wg"] = wg_key
    stats["timestamp"] = datetime.now().isoformat()
    stats["total_mb"] = round(stats["total_bytes"] / 1024 / 1024, 1)
    write_json_atomic(stats_path, stats)


def process_wg(wg_key, workers=10, limit=None):
    """특정 WG의 모든 첨부 다운로드.

    반환값: 입력이 있고 이번 실행에서 실패한 첨부가 없으면 True. 호출부가 종료 코드로 옮긴다.
    """
    if workers < 1 or (limit is not None and limit < 1):
        raise ValueError("workers와 limit은 1 이상이어야 합니다")
    msg_dir = source_path(wg_key) / "messages"
    attach_dir = source_path(wg_key) / "attachments"
    log_dir = log_path(wg_key)

    if not msg_dir.exists():
        print(f"  ✗ [{wg_key}] messages 디렉토리 없음")
        return False

    # 다운로드 대상 수집
    tasks = []  # (url, out_path, msg_id, archive_code, filename)
    msg_files = sorted(msg_dir.rglob("*.json"))
    if limit is not None:
        msg_files = msg_files[:limit]
    if not msg_files:
        print(f"  ✗ [{wg_key}] 메시지 입력 없음")
        return False

    input_errors = 0
    identities = set()
    for mf in msg_files:
        try:
            d = json.loads(mf.read_text(encoding='utf-8'))
            if not isinstance(d, dict) or not isinstance(d.get("parts", []), list):
                raise ValueError("메시지 객체와 parts 목록이 필요합니다")
            if any(not isinstance(part, dict) for part in d.get("parts", [])):
                raise ValueError("parts의 각 항목은 객체여야 합니다")
            if any(part.get(field) is not None and not isinstance(part[field], str)
                   for part in d.get("parts", []) for field in ("url", "mime_type")):
                raise ValueError("첨부 url과 mime_type은 문자열이어야 합니다")
            msg_id = d.get("msg_id", mf.stem)
            archive_code = d.get("archive_code", mf.parent.name)
            if (not isinstance(msg_id, str) or not msg_id.strip() or msg_id in {".", ".."}
                    or any(c in '/\\' or ord(c) < 32 for c in msg_id)):
                raise ValueError("유효한 msg_id 문자열이 필요합니다")
            if not isinstance(archive_code, str) or parse_archive_code(archive_code) != archive_code:
                raise ValueError("유효한 archive_code가 필요합니다")
            if d.get('wg', wg_key) != wg_key:
                raise ValueError("메시지 WG가 요청 범위와 다릅니다")
            identity = (archive_code, msg_id)
            if identity in identities:
                raise ValueError("메시지 신원이 중복됩니다")
            identities.add(identity)
            for part in d.get('parts', []):
                mime, url = part.get('mime_type') or '', part.get('url') or ''
                if url and mime not in ('text/plain', 'text/html', ''):
                    checked_attachment_url(url)
        except (OSError, ValueError, TypeError, argparse.ArgumentTypeError) as exc:
            print(f"  ✗ [{wg_key}] 메시지 입력 오류: {mf}: {exc}")
            input_errors += 1
            continue

        used_names = set()
        for i, part in enumerate(d.get("parts", [])):
            mime = part.get("mime_type") or ""
            url = part.get("url") or ""
            if not url:
                continue
            if mime in ("text/plain", "text/html", ""):
                continue
            url = checked_attachment_url(url)

            base_filename = safe_filename(mime) if mime else f"part_{i}"

            # 파일명 충돌 방지: 같은 이름이면 _2, _3 등 인덱스 추가.
            # 이 메시지에서 이미 배정한 최종 이름 전부와 비교한다. 원래 이름이 `data_2.zip`
            # 인 첨부나, 정제 뒤 이름이 같아진 첨부가 만든 이름과 겹치지 않게 하기 위해서다.
            filename = base_filename
            n = 1
            while filename in used_names:
                n += 1
                name_parts = base_filename.rsplit('.', 1)
                if len(name_parts) == 2:
                    filename = f"{name_parts[0]}_{n}.{name_parts[1]}"
                else:
                    filename = f"{base_filename}_{n}"
            used_names.add(filename)

            try:
                out_path = checked_attachment_path(attach_dir, archive_code, msg_id, filename)
                if out_path.is_file() and out_path.stat().st_size > 0:
                    continue  # 이미 다운로드됨
            except (OSError, ValueError) as exc:
                print(f"  ✗ [{wg_key}] 첨부 경로 오류: {exc}")
                input_errors += 1
                continue

            tasks.append((url, out_path, msg_id, archive_code, filename))

    if input_errors:
        print(f"  ✗ [{wg_key}] 읽을 수 없는 메시지 {input_errors}개 — 기존 첨부와 실행 기록을 보존합니다")
        return False

    print(f"\n{'='*60}")
    print(f"[{wg_key}] 첨부 파일 다운로드")
    print(f"  대상: {len(tasks)}개")
    print(f"  저장: {attach_dir}")
    print(f"  workers: {workers}, rate: {BUCKET_RATE} req/s")
    print(f"{'='*60}")

    stats = {"ok": 0, "failed": 0, "total_bytes": 0}
    log_dir.mkdir(parents=True, exist_ok=True)
    if not tasks:
        write_run_reports(log_dir, wg_key, stats, [])
        print(f"  ✓ [{wg_key}] 모두 다운로드 완료")
        return True

    failed_list = []

    def _do_download(task):
        url, out_path, msg_id, arc, fname = task
        size = download_one(url, out_path)
        if size is not None:
            return "ok", size, None
        else:
            return "failed", 0, {"msg_id": msg_id, "archive_code": arc, "filename": fname, "url": url}

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(_do_download, t): t for t in tasks}
        done_count = 0
        for future in as_completed(futures):
            status, size, fail_info = future.result()
            stats[status] = stats.get(status, 0) + 1
            stats["total_bytes"] += size
            if fail_info:
                failed_list.append(fail_info)
            done_count += 1
            if done_count % 1000 == 0:
                mb = stats["total_bytes"] / 1024 / 1024
                print(f"  [{wg_key}] {done_count}/{len(tasks)} | ok={stats['ok']} fail={stats['failed']} | {mb:.1f}MB")

    mb = stats["total_bytes"] / 1024 / 1024
    mark = "✓" if not failed_list else "✗"
    print(f"\n  {mark} [{wg_key}] 끝: ok={stats['ok']}, failed={stats['failed']}, {mb:.1f}MB")

    write_run_reports(log_dir, wg_key, stats, failed_list)
    return not failed_list


def main():
    parser = argparse.ArgumentParser(description='이메일 첨부 파일 다운로드')
    parser.add_argument('--wg', default='ALL')
    parser.add_argument('--workers', type=positive_int, default=15)
    parser.add_argument('--limit', type=positive_int, default=None)
    args = parser.parse_args()

    if args.wg.upper() == 'ALL':
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip().upper() for w in args.wg.split(',')]
    invalid = [w for w in targets if w not in WG_LIST_NAMES]
    if invalid:
        print(f"✗ 잘못된 WG 이름: {invalid}")
        return 2

    failed_wgs = [wg for wg in targets
                  if not process_wg(wg, workers=args.workers, limit=args.limit)]
    if failed_wgs:
        print(f"✗ 실패가 있는 WG: {failed_wgs}")
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
