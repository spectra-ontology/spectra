#!/usr/bin/env python3
"""07_download_attachments.py — 이메일 첨부 파일 다운로드 (이미지, 문서 등).

배경: 불완전한 메시지 입력으로 기존 첨부 실패 기록을 덮어쓰지 않는다.
Spec: scripts/common/corpus-collection/docs/emails.md (첨부 파일).
Ontology: 없음. Cycle: 없음. LLM 호출: 없음.

모든 메시지의 parts에서 비텍스트 첨부를 다운로드.
data/data_raw/emails/{tsg_group}/{WG}/attachments/{archive_code}/{msg_id}/{filename}에 저장한다.

Usage:
    python3 src/scripts/emails/07_download_attachments.py --wg RAN5
    python3 src/scripts/emails/07_download_attachments.py --wg RAN1 --workers 10
    python3 src/scripts/emails/07_download_attachments.py --wg ALL --workers 10
"""

import json
import re
import time
import threading
import argparse
import requests
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed


from common import WG_LIST_NAMES, source_headers, data_raw_path, log_path, write_atomic, safe_child_path

# Token Bucket rate limiter (12 req/s, burst 20)
_bucket_lock = threading.Lock()
_bucket_tokens = 20.0
_bucket_last = time.monotonic()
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
            now = time.monotonic()
            _bucket_tokens = min(BUCKET_CAP, _bucket_tokens + (now - _bucket_last) * BUCKET_RATE)
            _bucket_last = now
            if _bucket_tokens >= 1.0:
                _bucket_tokens -= 1.0
                return
        time.sleep(0.05)


def download_one(url, out_path, max_retries=3):
    """파일 1개 다운로드. 성공 시 파일 크기, 실패 시 None."""
    headers = source_headers()
    for attempt in range(max_retries):
        _acquire_token()
        try:
            resp = requests.get(url, headers=headers, timeout=60)
            if resp.status_code == 429:
                time.sleep(60)
                continue
            if resp.status_code == 503 and attempt < max_retries - 1:
                time.sleep(30 * (attempt + 1))
                continue
            resp.raise_for_status()

            # 응답 내용 검증 — ETSI 에러 페이지 감지
            content = resp.content
            header_check = content[:100]
            is_error = any(sig in header_check for sig in ERROR_SIGNATURES)
            if is_error:
                # 에러 HTML 뒤에 실제 바이너리가 붙어있는 경우 추출 시도
                # PNG: \x89PNG, JPEG: \xff\xd8, GIF: GIF, ZIP: PK
                for sig in (b'\x89PNG', b'\xff\xd8', b'GIF8', b'PK'):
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
            if not content:
                return None
            write_atomic(out_path, content)
            return len(content)
        except requests.HTTPError:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            return None
        except requests.RequestException:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            return None
    return None


def safe_filename(name):
    """파일명에서 위험 문자 제거."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)
    if len(name) > 200:
        name = name[:200]
    return name or 'unnamed'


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
            # MIME의 +xml/+zip 접미사는 유지하고 실제 encoded-word 누출만 제거합니다.
            from urllib.parse import quote, unquote
            mime = unquote(v).split(';', 1)[0]
            mime = re.split(r'\+=\?', mime, maxsplit=1)[0]
            v = quote(mime.strip(), safe='')
        elif k == 'N':
            v = v.replace('%A0', '%20').replace('%0A', '').replace('%0D', '')
            v = re.sub(r'%3D%3F.*?%3F%3D', '', v, flags=re.IGNORECASE)
        out.append(f"{k}={v}")
    cleaned = base + '?' + '&'.join(out)
    # raw 제어문자/NBSP 잔여 제거
    cleaned = cleaned.replace('\r', '').replace('\n', '').replace('\xa0', '%20')
    return cleaned


def process_wg(wg_key, workers=10, limit=None):
    """특정 WG의 모든 첨부 다운로드."""
    if (type(workers) is not int or workers < 1
            or limit is not None and (type(limit) is not int or limit < 1)):
        raise ValueError('workers와 limit은 양의 정수여야 합니다')
    msg_dir = data_raw_path("emails", wg_key) / "messages"
    attach_dir = data_raw_path("emails", wg_key) / "attachments"
    log_dir = log_path("emails", wg_key)
    log_dir.mkdir(parents=True, exist_ok=True)

    if not msg_dir.exists():
        print(f"  ✗ [{wg_key}] messages 디렉토리 없음")
        return 1

    # 이미 다운로드된 파일 목록을 한 번에 수집 (glob)
    print("  기존 파일 스캔 중...")
    existing = set()
    if attach_dir.exists():
        for p in attach_dir.rglob("*"):
            if p.is_file() and p.stat().st_size > 0:
                existing.add(str(p))
    print(f"  기존 파일: {len(existing)}개")

    # 다운로드 대상 수집
    tasks = []  # (url, out_path, msg_id, archive_code, filename)
    msg_files = sorted(msg_dir.rglob("*.json"))
    if limit:
        msg_files = msg_files[:limit]
    if not msg_files:
        print(f"  ✗ [{wg_key}] 메시지 JSON이 없어 첨부 수집을 판정할 수 없음")
        return 1

    unreadable = []
    message_identities, destinations = set(), set()
    for mf in msg_files:
        try:
            d = json.loads(mf.read_text(encoding='utf-8'))
            if (not isinstance(d, dict) or not all(isinstance(d.get(key), str) and d[key].strip()
                    for key in ('msg_id', 'archive_code')) or not isinstance(d.get('parts'), list)
                    or d.get('fetch_status') == 'detail_failed'):
                raise ValueError('메시지 신원과 parts 목록을 확인하세요')
            identity = d['archive_code'], d['msg_id']
            if identity in message_identities:
                raise ValueError('중복 메시지 신원입니다')
            message_identities.add(identity)
            for part in d['parts']:
                if (not isinstance(part, dict) or not isinstance(part.get('mime_type'), str)
                        or not part['mime_type'].strip() or not isinstance(part.get('url'), str)
                        or not part['url'].strip()):
                    raise ValueError('첨부 part의 MIME과 URL을 확인하세요')
        except (OSError, UnicodeError, ValueError, TypeError) as error:
            unreadable.append((mf, error))
            continue

        msg_id = d['msg_id']
        archive_code = d['archive_code']
        safe_mid = msg_id.replace('/', '_').replace('\\', '_')

        seen_names = {}
        for part in d['parts']:
            mime, url = part['mime_type'], part['url']
            if mime in ("text/plain", "text/html"):
                continue
            url = clean_attachment_url(url)

            base_filename = safe_filename(mime)

            # 파일명 충돌 방지: 같은 이름이면 _2, _3 등 인덱스 추가
            if base_filename in seen_names:
                seen_names[base_filename] += 1
                name_parts = base_filename.rsplit('.', 1)
                if len(name_parts) == 2:
                    filename = f"{name_parts[0]}_{seen_names[base_filename]}.{name_parts[1]}"
                else:
                    filename = f"{base_filename}_{seen_names[base_filename]}"
            else:
                seen_names[base_filename] = 1
                filename = base_filename

            out_path = safe_child_path(attach_dir, archive_code, safe_mid, filename)
            if out_path in destinations:
                unreadable.append((mf, ValueError('첨부 저장 경로가 중복됩니다')))
                continue
            destinations.add(out_path)

            if str(out_path) in existing:
                continue  # 이미 다운로드됨

            tasks.append((url, out_path, msg_id, archive_code, filename))

    if unreadable:
        print(f"  ✗ [{wg_key}] 메시지 {len(unreadable)}개를 읽지 못해 첨부 수집 중단")
        for path, error in unreadable:
            print(f"    {path}: {error}")
        return 1

    print(f"\n{'='*60}")
    print(f"[{wg_key}] 첨부 파일 다운로드")
    print(f"  대상: {len(tasks)}개")
    print(f"  저장: {attach_dir}")
    print(f"  workers: {workers}, rate: {BUCKET_RATE} req/s")
    print(f"{'='*60}")

    if not tasks:
        print(f"  ✓ [{wg_key}] 모두 다운로드 완료")
        write_atomic(log_dir / "07_failed_attachments.jsonl", "")
        return 0

    stats = {"ok": 0, "failed": 0, "total_bytes": 0}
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
    print(f"\n  ✓ [{wg_key}] 완료: ok={stats['ok']}, failed={stats['failed']}, {mb:.1f}MB")

    # 실패 목록 저장
    fail_path = log_dir / "07_failed_attachments.jsonl"
    write_atomic(fail_path, ''.join(json.dumps(item, ensure_ascii=False) + '\n'
                                    for item in failed_list))
    if failed_list:
        print(f"  ⚠ 실패 {len(failed_list)}건 → {fail_path}")

    # 통계 저장
    stats_path = log_dir / "07_download_attachments.json"
    stats["wg"] = wg_key
    stats["timestamp"] = datetime.now().isoformat()
    stats["total_mb"] = round(mb, 1)
    write_atomic(stats_path, json.dumps(stats, indent=2))
    return 1 if failed_list else 0


def main():
    parser = argparse.ArgumentParser(description='이메일 첨부 파일 다운로드')
    parser.add_argument('--wg', default='ALL')
    parser.add_argument('--workers', type=int, default=15)
    parser.add_argument('--limit', type=int, default=None)
    args = parser.parse_args()

    if args.wg.upper() == 'ALL':
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip().upper() for w in args.wg.split(',')]

    if any(wg not in WG_LIST_NAMES for wg in targets):
        parser.error("잘못된 WG 이름입니다")
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("workers와 limit은 양수여야 합니다")
    failed = False
    for wg in targets:
        try:
            failed = bool(process_wg(wg, workers=args.workers, limit=args.limit)) or failed
        except (OSError, ValueError, RuntimeError) as exc:
            print(f'[{wg}] 실패: {exc}')
            failed = True
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
