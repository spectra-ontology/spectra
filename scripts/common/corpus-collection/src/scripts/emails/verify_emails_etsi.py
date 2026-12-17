#!/usr/bin/env python3
"""
ETSI listserv archives 전수 검증.

각 WG의 ETSI listserv 메인 archive page를 1회 GET 하여 archive entries(YYMM[A-E][_N])를
추출하고, 로컬 archives.jsonl 의 archive_code 셋과 비교한다.

- 수집기의 NR 준비 기간과 같은 범위 비교: archive_code 의 YY/MM ≥ 2016-03
- WG 전체 대상 (RAN1-5, TSG_RAN)
- 결과: logs/audit/emails_etsi_verify_YYYYMMDD_HHMMSS.json

Usage:
    python3 src/scripts/emails/verify_emails_etsi.py [--wg RAN1]
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup


THIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(THIS_DIR))
from common import (source_headers, WG_LIST_NAMES, data_raw_path, archive_code_year_month,
                    load_archive_records)  # noqa: E402

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
BASE_URL = "https://list.etsi.org/scripts/wa.exe"

ACCEPT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# 수집기 01_crawl_archives.py와 같은 NR 준비 기간.
NR_CUTOFF_YEAR = 2016
NR_CUTOFF_MONTH = 3

def is_nr_archive(code: str) -> bool:
    ym = archive_code_year_month(code)
    if not ym:
        return False
    y, m = ym
    if y > NR_CUTOFF_YEAR:
        return True
    if y == NR_CUTOFF_YEAR and m >= NR_CUTOFF_MONTH:
        return True
    return False


def fetch_etsi_archives(wg_key: str, session: requests.Session):
    """ETSI listserv main page에서 archive_code 셋을 추출. (codes_set, status, note)."""
    list_name = WG_LIST_NAMES[wg_key]
    url = f"{BASE_URL}?A0={list_name}"
    try:
        resp = session.get(url, headers={**source_headers(), **ACCEPT_HEADERS}, timeout=45)
    except requests.RequestException as e:
        return None, None, f"request_error: {e}", url
    if resp.status_code != 200:
        return None, resp.status_code, f"http_status_{resp.status_code}", url

    soup = BeautifulSoup(resp.text, "html.parser")
    codes = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "A1=ind" not in href:
            continue
        try:
            code_part = href.split("A1=ind")[1].split("&")[0]
        except IndexError:
            continue
        if archive_code_year_month(code_part) is not None:
            codes.add(code_part)
    return (codes if codes else None), resp.status_code, "ok" if codes else "no_archives_found", url


def load_local_archives(wg_key: str):
    path = data_raw_path("emails", wg_key) / "archives.jsonl"
    if not path.exists():
        return None, str(path)
    codes = {record['archive_code'] for record in load_archive_records(path)}
    return codes, str(path)


def verify_wg(wg_key: str, session: requests.Session):
    etsi_codes, http_status, note, etsi_url = fetch_etsi_archives(wg_key, session)
    try:
        local_codes, local_path = load_local_archives(wg_key)
    except (OSError, ValueError) as exc:
        return {'wg': wg_key, 'etsi_url': etsi_url, 'http_status': http_status,
                'error': True, 'note': f'local_input_error: {exc}'}

    result = {
        "wg": wg_key,
        "etsi_url": etsi_url,
        "http_status": http_status,
        "note": note,
        "local_path": local_path,
        "local_exists": local_codes is not None,
    }

    if etsi_codes is None:
        result["error"] = True
        return result

    if local_codes is None:
        local_codes = set()

    # NR 필터 적용
    etsi_all = sorted(etsi_codes)
    etsi_nr = {c for c in etsi_codes if is_nr_archive(c)}
    local_nr = {c for c in local_codes if is_nr_archive(c)}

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
        "match": not missing and not extra and result['local_exists'],
        "etsi_oldest": etsi_all[0] if etsi_all else None,
        "etsi_newest": etsi_all[-1] if etsi_all else None,
    })
    return result


def main():
    parser = argparse.ArgumentParser(description="ETSI archives vs 로컬 archives.jsonl 검증")
    parser.add_argument("--wg", default="ALL",
                        help="검증 대상 WG (예: RAN1 / RAN1,RAN2 / ALL)")
    parser.add_argument("--sleep", type=float, default=1.5,
                        help="WG 사이 요청 간 sleep 초 (default 1.5)")
    args = parser.parse_args()

    if args.wg.upper() == "ALL":
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip() for w in args.wg.split(",")]

    invalid = [w for w in targets if w not in WG_LIST_NAMES]
    if invalid:
        print(f"잘못된 WG: {invalid}. 사용 가능: {list(WG_LIST_NAMES.keys())}")
        sys.exit(1)

    session = requests.Session()
    results = []
    for wg in targets:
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

    out_dir = WORKSPACE_ROOT / "logs" / "audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = out_dir / f"emails_etsi_verify_{ts}.json"
    payload = {
        "generated_at": datetime.now().isoformat(),
        "nr_cutoff": f"{NR_CUTOFF_YEAR}-{NR_CUTOFF_MONTH:02d}",
        "summary": summary,
        "results": results,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print()
    print("=" * 60)
    print(f"결과 저장: {out_path}")
    print(f"요약: {summary}")
    print("=" * 60)
    return 0 if results and all(not r.get('error') and r.get('match') for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
