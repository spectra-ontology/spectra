#!/usr/bin/env python3
"""
ETSI listserv archive 목록 검증.

각 WG의 ETSI listserv 메인 archive page를 1회 GET 하여 archive 코드를 추출하고,
로컬 archives.jsonl 의 archive_code 셋과 비교한다.

- 비교 대상은 01_crawl_archives 가 모으는 범위와 같다: `common.is_nr_archive_code`
  (2016-03 = 1603A 이후, 분할본 `YYMM[A-E]_N` 포함). 기준이 다르면 수집기가 모은
  archive 일부가 대조에서 빠진다.
- 6단위 대상 (RAN1~5, TSG_RAN)
- 결과: logs/tsg/RAN/email/audit/emails_etsi_verify_YYYYMMDD_HHMMSS_ffffff.json
- 종료 코드: 모든 WG의 로컬 목록이 유효하고 현재 ETSI NR archive가 모두 있으면 0,
  목록 오류·조회 실패·누락은 1, 잘못된 WG 이름은 2. 로컬에만 있는 archive는 별도 집계한다.

Usage:
    python3 scripts/tsg/RAN/email/common/phase-0/verify_emails_etsi.py [--wg RAN1]
"""
import argparse
import math
import sys
import time
from datetime import datetime
from contextlib import closing

import requests

from common import source_headers, NR_CUTOFF_YYYYMM, WG_LIST_NAMES, WORKSPACE_ROOT, audit_log_path, is_nr_archive_code, source_path, archive_links

sys.path.insert(0, str(WORKSPACE_ROOT / 'scripts' / 'common' / 'common'))
from atomic_io import write_json_atomic
from email_message_index import load_archive_records


BASE_URL = "https://list.etsi.org/scripts/wa.exe"


def fetch_etsi_archives(wg_key: str, session: requests.Session):
    """ETSI 목록에서 (codes_set, status, note, source_url)을 반환한다."""
    list_name = WG_LIST_NAMES[wg_key]
    url = f"{BASE_URL}?A0={list_name}"
    try:
        with closing(session.get(url, headers=source_headers(), timeout=45, allow_redirects=False)) as resp:
            if resp.status_code != 200:
                return None, resp.status_code, f"http_status_{resp.status_code}", url
            codes = {code for code, _ in archive_links(resp.text, wg_key)}
            return codes, resp.status_code, "ok" if codes else "no_archives_found", url
    except requests.RequestException as e:
        return None, None, f"request_error: {e}", url


def load_local_archives(wg_key: str):
    path = source_path(wg_key) / "archives.jsonl"
    if path.is_symlink():
        raise ValueError('로컬 archive 목록은 일반 파일이어야 합니다')
    if not path.exists():
        return None, str(path)
    records = load_archive_records(path)
    if any(record.get('wg', wg_key) != wg_key for record in records):
        raise ValueError('로컬 archive 목록의 WG가 선택 단위와 다릅니다')
    return {record['archive_code'] for record in records}, str(path)


def verify_wg(wg_key: str, session: requests.Session):
    result = {
        "wg": wg_key,
        "etsi_url": f'{BASE_URL}?A0={WG_LIST_NAMES[wg_key]}',
        "http_status": None,
        "local_path": str(source_path(wg_key) / 'archives.jsonl'),
        "local_exists": False,
    }
    try:
        local_codes, local_path = load_local_archives(wg_key)
    except (OSError, ValueError) as exc:
        result.update(error=True, note=f'local_archive_error: {exc}')
        return result
    result.update(local_path=local_path, local_exists=local_codes is not None)
    if local_codes is None:
        result.update(error=True, note='local_archives_missing')
        return result
    etsi_codes, http_status, note, etsi_url = fetch_etsi_archives(wg_key, session)
    result.update(etsi_url=etsi_url, http_status=http_status, note=note)

    # 링크가 하나도 없으면 페이지 꼴이 바뀐 것이다. 빈 집합끼리 비교하면 빠진 것 0 으로 통과한다.
    if not etsi_codes:
        result["error"] = True
        return result

    etsi_nr = {c for c in etsi_codes if is_nr_archive_code(c)}
    local_nr = {c for c in local_codes if is_nr_archive_code(c)}
    if not etsi_nr:
        result.update(error=True, note='no_nr_archives_found')
        return result

    missing = sorted(etsi_nr - local_nr)  # ETSI엔 있는데 우리 없음
    extra = sorted(local_nr - etsi_nr)    # 우리만 있고 ETSI엔 없음 (드물지만)

    result.update({
        "etsi_total": len(etsi_codes),
        "etsi_nr": len(etsi_nr),
        "local_total": len(local_codes),
        "local_nr": len(local_nr),
        "missing_count": len(missing),
        "missing_archives": missing,
        "extra_count": len(extra),
        "extra_archives": extra,
        "match": len(missing) == 0,
        "etsi_nr_oldest": min(etsi_nr) if etsi_nr else None,
        "etsi_nr_newest": max(etsi_nr) if etsi_nr else None,
    })
    return result


def main():
    parser = argparse.ArgumentParser(description="ETSI archives vs 로컬 archives.jsonl 검증")
    parser.add_argument("--wg", default="ALL",
                        help="검증 대상 WG (예: RAN1 / RAN1,RAN2 / ALL)")
    parser.add_argument("--sleep", type=float, default=1.5,
                        help="WG 사이 요청 간 sleep 초 (default 1.5)")
    args = parser.parse_args()
    if not math.isfinite(args.sleep) or args.sleep < 0:
        parser.error('--sleep은 유한한 0 이상의 초여야 합니다')

    if args.wg.upper() == "ALL":
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip().upper() for w in args.wg.split(",")]

    invalid = [w for w in targets if w not in WG_LIST_NAMES]
    if invalid:
        print(f"잘못된 WG: {invalid}. 사용 가능: {list(WG_LIST_NAMES.keys())}")
        return 2

    results = []
    with closing(requests.Session()) as session:
        for index, wg in enumerate(targets):
            print(f"[verify] {wg} ...", flush=True)
            r = verify_wg(wg, session)
            if r.get("error"):
                print(f"  ! {wg} 실패: status={r.get('http_status')} note={r.get('note')}")
            else:
                print(
                    f"  ETSI total={r['etsi_total']} NR={r['etsi_nr']} | "
                    f"local total={r['local_total']} NR={r['local_nr']} | "
                    f"missing={r['missing_count']} extra={r['extra_count']}"
                )
            results.append(r)
            if index + 1 < len(targets):
                time.sleep(args.sleep)

    summary = {
        "wg_count": len(results),
        "wg_ok": sum(1 for r in results if not r.get("error") and r.get("match")),
        "wg_with_missing": sum(1 for r in results if not r.get("error") and not r.get("match")),
        "wg_failed": sum(1 for r in results if r.get("error")),
        "total_missing": sum(r.get("missing_count", 0) for r in results),
        "total_etsi_nr": sum(r.get("etsi_nr", 0) or 0 for r in results),
        "total_local_nr": sum(r.get("local_nr", 0) or 0 for r in results),
    }

    out_dir = audit_log_path()
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    out_path = out_dir / f"emails_etsi_verify_{ts}.json"
    payload = {
        "generated_at": datetime.now().isoformat(),
        "nr_cutoff_yyyymm": NR_CUTOFF_YYYYMM,
        "summary": summary,
        "results": results,
    }
    write_json_atomic(out_path, payload)

    print()
    print("=" * 60)
    print(f"결과 저장: {out_path.relative_to(WORKSPACE_ROOT)}")
    print(f"요약: {summary}")
    print("=" * 60)
    return 0 if summary["wg_ok"] == summary["wg_count"] else 1


if __name__ == "__main__":
    sys.exit(main())
