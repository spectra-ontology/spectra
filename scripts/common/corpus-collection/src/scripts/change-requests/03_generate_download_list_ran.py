#!/usr/bin/env python3
"""
aria2c 다운로드 리스트 생성기 (WG + TSG TDoc 모두) - RAN 통합

각 RAN WG의 cr_list.csv에서 wg_tdoc_url, tsg_tdoc_url을 모두 읽어
Portal redirect에서 FTP URL을 추출하고 aria2c 입력 파일을 생성.

저장 경로:
  data/data_raw/change-requests/{TSG_OF[wg]}/{wg}/{release}/wg_docs/   ← WG TDoc ZIP
  data/data_raw/change-requests/{TSG_OF[wg]}/{wg}/{release}/TSG/       ← TSG TDoc ZIP

Usage:
    python3 src/scripts/change-requests/03_generate_download_list_ran.py
"""

import csv, re, time, argparse, requests, urllib3, sys
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'meetings'))
from ran_common import source_headers, write_text_atomic

TSG_OF = {
    "RAN1": "tsg_ran", "RAN2": "tsg_ran", "RAN3": "tsg_ran", "RAN4": "tsg_ran", "RAN5": "tsg_ran",
    "TSG_RAN": "plenary",
}



WGS = ["RAN1", "RAN2", "RAN3", "RAN4", "RAN5"]
_RELEASE_DIR = re.compile(r"^Rel-(\d+)$")


def discover_releases(wg):
    """WG 의 cr_list 폴더 아래 Rel-N(N>=15) 이름을 번호 차례로 돌려준다.

    RAN CR 목록의 릴리스 범위는 Rel-15 이상 전부이고 상한을 두지 않는다(03b 의 is_nr_release 와 같은 규칙).
    """
    root = BASE / f"data/data_raw/change-requests/{TSG_OF[wg]}/{wg}"
    if not root.is_dir():
        return []
    found = []
    for p in root.iterdir():
        m = _RELEASE_DIR.match(p.name)
        if m and p.is_dir() and int(m.group(1)) >= 15:
            found.append((int(m.group(1)), p.name))
    return [name for _, name in sorted(found)]


def extract_ftp_url_from_portal(portal_url):
    if not portal_url or portal_url == '-':
        return ''
    headers = source_headers()
    try:
        r = requests.get(portal_url, headers=headers, timeout=15)
        r.raise_for_status()
        m = re.search(r"window\.location\.href='(https://www\.3gpp\.org/ftp/[^']+)'", r.text)
        if m:
            return m.group(1).replace('www.3gpp.org/ftp/ftp/', 'www.3gpp.org/ftp/')
    except Exception:
        pass
    return ''


def extract_ftp_url_with_retry(kind, tdoc, portal_url, max_retries=3):
    for _ in range(max_retries):
        ftp = extract_ftp_url_from_portal(portal_url)
        if ftp:
            return {'kind': kind, 'tdoc': tdoc, 'ftp_url': ftp}
        time.sleep(0.5)
    return {'kind': kind, 'tdoc': tdoc, 'ftp_url': ''}


def generate_for_release(wg, release_name, max_workers=20):
    csv_path = BASE / f"data/data_raw/change-requests/{TSG_OF[wg]}/{wg}/{release_name}/metadata/cr_list.csv"
    if not csv_path.exists():
        print(f"    ✗ {csv_path} not found (skip)")
        return [], [], True

    wg_seen, tsg_seen = {}, {}
    with open(csv_path, encoding='utf-8') as f:
        for row in csv.DictReader(f):
            w_t = (row.get('wg_tdoc') or '').strip()
            w_u = (row.get('wg_tdoc_url') or '').strip()
            t_t = (row.get('tsg_tdoc') or '').strip()
            t_u = (row.get('tsg_tdoc_url') or '').strip()
            if w_t and w_t != '-' and w_u and w_t not in wg_seen:
                wg_seen[w_t] = w_u
            if t_t and t_t != '-' and t_u and t_t not in tsg_seen:
                tsg_seen[t_t] = t_u

    print(f"    WG TDocs: {len(wg_seen)}, TSG TDocs: {len(tsg_seen)} → extracting FTP URLs (workers={max_workers})")
    if not wg_seen and not tsg_seen:
        return [], [], True

    tasks = [('wg', t, u) for t, u in wg_seen.items()] + [('tsg', t, u) for t, u in tsg_seen.items()]
    wg_results, tsg_results = [], []
    fail = 0
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = [ex.submit(extract_ftp_url_with_retry, k, t, u) for k, t, u in tasks]
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            if r['ftp_url']:
                if r['kind'] == 'wg':
                    wg_results.append(r)
                else:
                    tsg_results.append(r)
            else:
                fail += 1
            if i % 500 == 0:
                print(f"      progress: {i}/{len(tasks)} (wg_ok={len(wg_results)}, tsg_ok={len(tsg_results)}, fail={fail})")
    print(f"    ✓ done: WG={len(wg_results)}, TSG={len(tsg_results)}, fail={fail}")

    wg_urls = [{'url': r['ftp_url'], 'filename': f"{r['tdoc']}.zip",
                'output_dir': f"data/data_raw/change-requests/{TSG_OF[wg]}/{wg}/{release_name}/wg_docs"}
               for r in wg_results]
    tsg_urls = [{'url': r['ftp_url'], 'filename': f"{r['tdoc']}.zip",
                 'output_dir': f"data/data_raw/change-requests/{TSG_OF[wg]}/{wg}/{release_name}/TSG"}
                for r in tsg_results]
    return wg_urls, tsg_urls, fail == 0


def write_aria2c_input_file(urls, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    for item in urls:
        name = item['filename']
        if (name in ('', '.', '..') or '/' in name or '\\' in name
                or any(ord(c) < 32 for value in item.values() for c in value)):
            raise ValueError('aria2c 항목의 저장 이름 또는 줄 형식이 올바르지 않습니다')
    content = ''.join(f"{item['url']}\n  dir={item['output_dir']}\n  out={item['filename']}\n"
                      for item in urls)
    write_text_atomic(output_path, content)
    print(f"  ✓ Saved {len(urls)} entries → {output_path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wg', type=str.upper, choices=WGS, help='RAN1-5 only')
    args = parser.parse_args()

    print("=" * 80)
    print("RAN aria2c Download List Generator (WG + TSG)")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)

    target_wgs = [args.wg] if args.wg else WGS
    failed = False
    for wg in target_wgs:
        all_wg_urls, all_tsg_urls = [], []
        print(f"\n  [{wg}]")
        releases = discover_releases(wg)
        if not releases:
            print(f"  ✗ [{wg}] Rel-N 폴더가 없다 - 먼저 01 크롤러를 돌린다")
            failed = True
        for release in releases:
            print(f"  [{wg}/{release}]")
            wg_urls, tsg_urls, success = generate_for_release(wg, release)
            failed = failed or not success
            all_wg_urls.extend(wg_urls)
            all_tsg_urls.extend(tsg_urls)
        out_dir = BASE / f"logs/change-requests/{TSG_OF[wg]}/{wg}"
        # 이번 결과가 비어도 목록을 다시 써서 04 가 지난 실행의 목록을 받지 않게 한다.
        # 실패 여부는 목록이 아니라 종료 코드(return 1)로 전한다.
        write_aria2c_input_file(all_wg_urls, out_dir / "aria2c_input_wg.txt")
        write_aria2c_input_file(all_tsg_urls, out_dir / "aria2c_input_tsg.txt")
        print(f"  [{wg}] Total: WG={len(all_wg_urls)}, TSG={len(all_tsg_urls)}")
    return 1 if failed else 0

if __name__ == '__main__':
    raise SystemExit(main())
