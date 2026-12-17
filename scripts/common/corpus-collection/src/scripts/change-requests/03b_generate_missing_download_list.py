#!/usr/bin/env python3
"""
누락 CR 검출 + FTP URL 추출 + aria2c input 파일 생성 (통합)

비교 기준:
  - data/data_raw/change-requests/portal_data_all_ran.json의 release별 CR 목록.
    WG 배정에는 02 분류기의 resolve_ran을 사용한다. 분류 CSV 대신 Portal 목록을
    직접 읽어 분류 과정에서 빠진 행도 확인한다.

처리 순서:
  1. Portal 목록에서 WG·TSG TDoc과 URL·release를 읽는다.
  2. 디스크 ZIP의 항목 목록이 비어 있지 않은지 확인한다. CRC는 별도 검사한다.
  3. (release, 자료 종류, TDoc 번호)를 대조해 누락 항목을 구한다.
  4. 누락 항목의 Portal redirect에서 FTP URL을 추출한다.
  5. 종류별 aria2c 입력 파일과 누락 보고서를 저장한다.

--dryrun은 URL 조회와 다운로드 목록 교체를 건너뛰고 요약 보고서만 저장한다.

Output:
  logs/change-requests/{tsg_group}/{WG}/aria2c_input_missing_wg.txt
  logs/change-requests/{tsg_group}/{WG}/aria2c_input_missing_tsg.txt
  logs/change-requests/missing_audit_report_{timestamp}.json (전체 요약)
"""

import json, re, time, argparse, requests, sys, zipfile
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'meetings'))
from ran_common import source_headers, write_text_atomic


_REL_RE = re.compile(r'^Rel-(\d+)$')

def is_nr_release(rel):
    """Rel-15 이후 전부 NR 대상 (절대 규칙 1). 상한 하드코딩 금지 — Rel-21+ 자동 포함."""
    m = _REL_RE.match(rel or '')
    return bool(m) and int(m.group(1)) >= 15

TSG_OF = {
    "RAN1": "tsg_ran", "RAN2": "tsg_ran", "RAN3": "tsg_ran", "RAN4": "tsg_ran", "RAN5": "tsg_ran",
}

ALL_WGS = ["RAN1","RAN2","RAN3","RAN4","RAN5"]

BASE = Path(__file__).resolve().parents[3]


def load_truth_ran():
    """portal_data_all_ran.json → {WG: list of dict} (포탈 원본 직접 — 파생물 경유 금지)"""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'classify02', Path(__file__).resolve().parent / '02_classify_and_distribute_ran.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    p = BASE / 'data/data_raw/change-requests/portal_data_all_ran.json'
    with open(p, encoding='utf-8') as f:
        data = json.load(f)
    out = {wg: [] for wg in ["RAN1","RAN2","RAN3","RAN4","RAN5"]}
    skipped = 0
    nr_rows = 0
    for rel, items in data.items():
        if not is_nr_release(rel):
            continue
        for it in items:
            nr_rows += 1
            wg = mod.resolve_ran(it)
            if wg is None:
                skipped += 1
                continue
            wt, wu = (it.get('wg_tdoc') or '').strip(), (it.get('wg_tdoc_url') or '').strip()
            tt, tu = (it.get('tsg_tdoc') or '').strip(), (it.get('tsg_tdoc_url') or '').strip()
            if wt and wt != '-' and wu:
                out[wg].append({'kind':'wg','tdoc':wt,'portal_url':wu,'release':rel})
            if tt and tt != '-' and tu:
                out[wg].append({'kind':'tsg','tdoc':tt,'portal_url':tu,'release':rel})
    if not nr_rows:
        raise ValueError('RAN NR 원본 CR이 0건입니다. 수집 입력을 확인하세요')
    if skipped:
        raise ValueError(f'RAN 소속을 확인하지 못한 원본 CR {skipped}건: 분류 결과를 확인하세요')
    return out


def collect_disk_zips(wg):
    """읽을 수 있는 ZIP의 (release, kind, tdoc) 신원. CRC는 다운로드 검증에서 확인한다."""
    root = BASE / f'data/data_raw/change-requests/{TSG_OF[wg]}/{wg}'
    if not root.exists():
        return set()
    found = set()
    for release in root.glob('Rel-*'):
        if not is_nr_release(release.name):
            continue
        for kind, folder in (('wg', 'wg_docs'), ('tsg', 'TSG')):
            for path in (release / folder).glob('*.zip'):
                try:
                    with zipfile.ZipFile(path) as archive:
                        if archive.infolist():
                            found.add((release.name, kind, path.stem))
                except (OSError, zipfile.BadZipFile):
                    continue
    return found


def extract_ftp_url(portal_url, max_retries=3):
    headers = source_headers()
    for _ in range(max_retries):
        try:
            r = requests.get(portal_url, headers=headers, timeout=15)
            r.raise_for_status()
            m = re.search(r"window\.location\.href='(https://www\.3gpp\.org/ftp/[^']+)'", r.text)
            if m:
                return m.group(1).replace('www.3gpp.org/ftp/ftp/', 'www.3gpp.org/ftp/')
        except Exception:
            pass
        time.sleep(0.5)
    return ''


def process_wg(wg, truth_rows, dryrun=False, max_workers=24):
    disk = collect_disk_zips(wg)
    # 같은 문서 이름도 release·자료 종류가 다르면 별도 다운로드 경로다.
    seen = {}
    for r in truth_rows:
        key = (r['release'], r['kind'], r['tdoc'])
        if key not in seen:
            seen[key] = r
    truth_count = len(seen)

    missing = [row for key, row in seen.items() if key not in disk]
    extra = sorted(disk - set(seen))

    print(f"[{wg}] truth={truth_count} disk_zips={len(disk)} missing={len(missing)} extra_on_disk={len(extra)}")

    if dryrun:
        return {'wg': wg, 'truth': truth_count, 'disk': len(disk),
                'missing': len(missing), 'extra': len(extra),
                'extra_samples': extra[:20], 'ftp_resolved': 0}

    # FTP URL resolve
    results = []
    fail = 0
    if missing:
        print(f"  → resolving FTP URLs (workers={max_workers}) ...")
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futs = {ex.submit(extract_ftp_url, r['portal_url']): r for r in missing}
            for i, f in enumerate(as_completed(futs), 1):
                r = futs[f]
                url = f.result()
                if url:
                    results.append({**r, 'ftp_url': url})
                else:
                    fail += 1
                if i % 500 == 0:
                    print(f"    progress: {i}/{len(missing)} ok={len(results)} fail={fail}")
        print(f"  ✓ resolved={len(results)} fail={fail}")

    # Write aria2c input files (wg + tsg separately)
    out_dir = BASE / f'logs/change-requests/{TSG_OF[wg]}/{wg}'
    out_dir.mkdir(parents=True, exist_ok=True)
    for kind in ('wg','tsg'):
        # 이번 누락이 0 이거나 이 kind 의 항목이 없어도 목록을 다시 써서 04b 가 지난 실행의 목록을 받지 않게 한다.
        # FTP 해석 실패는 목록이 아니라 ftp_failed 와 종료 코드로 전한다.
        items = [r for r in results if r['kind']==kind]
        sub = 'wg_docs' if kind=='wg' else 'TSG'
        out_path = out_dir / f'aria2c_input_missing_{kind}.txt'
        content = []
        for r in items:
            if (re.fullmatch(r'Rel-\d+', r['release']) is None
                    or r['tdoc'] in ('', '.', '..') or '/' in r['tdoc'] or '\\' in r['tdoc']
                    or any(ord(c) < 32 for c in r['tdoc'] + r['ftp_url'])):
                raise ValueError('aria2c 항목의 저장 이름 또는 줄 형식이 올바르지 않습니다')
            dst = f'data/data_raw/change-requests/{TSG_OF[wg]}/{wg}/{r["release"]}/{sub}'
            content.append(f"{r['ftp_url']}\n  dir={dst}\n  out={r['tdoc']}.zip\n")
        write_text_atomic(out_path, ''.join(content))
        print(f"  → {out_path} ({len(items)} entries)")

    return {'wg': wg, 'truth': truth_count, 'disk': len(disk),
            'missing': len(missing), 'extra': len(extra),
            'extra_samples': extra[:20], 'ftp_resolved': len(results),
            'ftp_failed': fail}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wg', help='특정 WG만 (콤마 구분 복수 지정 가능, 예: RAN1,RAN4)')
    ap.add_argument('--dryrun', action='store_true', help='FTP resolve 건너뛰고 카운트만')
    ap.add_argument('--workers', type=int, default=24)
    args = ap.parse_args()
    if args.workers < 1:
        ap.error('--workers는 양수여야 합니다')

    print("="*80)
    print("Missing CR Audit + Download-list Generator")
    print(f"Time: {datetime.now()}")
    print("="*80)

    try:
        truth = load_truth_ran()
    except (OSError, ValueError) as exc:
        print(f'원본 CR을 확인할 수 없습니다: {exc}')
        return 1

    targets = [w.strip().upper() for w in args.wg.split(',')] if args.wg else ALL_WGS
    if any(w not in ALL_WGS for w in targets):
        ap.error('--wg는 RAN1~RAN5여야 합니다')
    summary = []
    for wg in targets:
        if wg not in truth:
            print(f"[{wg}] no truth source — skip")
            continue
        summary.append(process_wg(wg, truth[wg], dryrun=args.dryrun, max_workers=args.workers))

    out = BASE / f'logs/change-requests/missing_audit_report_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(out, json.dumps({'generated_at': datetime.now().isoformat(),
                                     'dryrun': args.dryrun, 'rows': summary}, indent=2))
    print(f"\n=== Summary saved: {out} ===")
    tot_missing = sum(r['missing'] for r in summary)
    tot_extra = sum(r['extra'] for r in summary)
    tot_resolved = sum(r.get('ftp_resolved',0) for r in summary)
    print(f"TOTAL missing: {tot_missing}, extra_on_disk: {tot_extra}, ftp_resolved: {tot_resolved}")
    return 1 if any(r.get('ftp_failed', 0) for r in summary) else 0


if __name__ == '__main__':
    raise SystemExit(main())
