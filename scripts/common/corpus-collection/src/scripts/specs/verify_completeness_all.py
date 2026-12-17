#!/usr/bin/env python3
"""verify_completeness_all.py — 전체 Spec release 집합 대조.

Spec: scripts/common/corpus-collection/docs/specs/release-aware-collection.md.
Ontology: 없음. Cycle: 없음. LLM 호출: 없음.
배경: 수집기의 공통 버전 선택으로 기대 집합을 계산한다.

모든 NR-active spec에 대해 FTP archive를 재열거하여 release별 최종본 집합을 계산하고,
디스크의 Rel-NN/ 집합과 비교한다. 샘플이 아닌 전수. 누락(FTP에 있는데 disk에 없음)/
과잉(disk에 있는데 FTP에 없음)을 보고. listing만 (다운로드 없음).
"""
import argparse, re, ssl, sys, urllib.request, time, json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from collect_release_finals import (SPEC_NUMBER_PATTERN, is_release_filename, release_finals,
                                    source_headers, write_atomic)

WORKSPACE = Path(__file__).resolve().parents[3]
SPECS_ROOT = WORKSPACE / "data" / "data_raw" / "specs"
CTX = ssl.create_default_context()


def fetch(url, retries=3):
    headers = source_headers()
    last = None
    for a in range(retries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers), context=CTX, timeout=60).read()
        except Exception as e:
            last = e
            time.sleep(1.5 * (a + 1))
    raise last


def ftp_release_set(spec):
    num = spec.replace(".", "")
    series = spec.split(".")[0]
    url = f"https://www.3gpp.org/ftp/Specs/archive/{series}_series/{spec}/"
    html = fetch(url).decode("utf-8", "replace")
    vers = sorted(set(re.findall(rf"{num}-([a-z0-9]{{3}})\.zip", html, re.I)))
    finals = release_finals(vers)
    if not finals:
        raise ValueError(f'{spec}: NR release 최종본을 관측하지 못했습니다')
    return finals


def disk_release_set(sp):
    out = {}
    for d in sp.iterdir():
        if d.is_dir() and d.name.startswith("Rel-"):
            if not re.fullmatch(r'Rel-\d+', d.name):
                raise ValueError(f'{d}: invalid release directory')
            zips = [f.name for f in d.glob("*.zip")]
            if len(zips) != 1:
                raise ValueError(f'{d}: expected exactly one ZIP, found {len(zips)}')
            release = int(d.name.split("-")[1])
            if not is_release_filename(sp.name, release, zips[0]):
                raise ValueError(f'{d}: archive name does not match spec/release')
            out[release] = zips[0]
    return out


def check(sp):
    spec = sp.name
    try:
        want = ftp_release_set(spec)
        have = disk_release_set(sp)
    except Exception as e:
        return {"spec": spec, "error": str(e)}
    # 누락: FTP에 release 있는데 disk에 그 release 없음
    miss_rel = sorted(set(want) - set(have))
    # 버전 불일치: 같은 release인데 disk 파일이 FTP 최종본과 다름
    ver_mismatch = []
    for rel in set(want) & set(have):
        want_fn = f"{spec.replace('.','')}-{want[rel]}.zip"
        if have[rel] != want_fn:
            ver_mismatch.append((rel, have[rel], want_fn))
    extra_rel = sorted(set(have) - set(want))
    return {"spec": spec, "miss_rel": miss_rel, "ver_mismatch": ver_mismatch, "extra_rel": extra_rel}


def main():
    ap = argparse.ArgumentParser(description='Spec FTP 전수 release 집합 대조')
    ap.add_argument('workers', type=int, nargs='?', default=8)
    ap.add_argument('--output', type=Path, help='명시한 경로에 JSON 결과를 원자적으로 저장')
    args = ap.parse_args()
    workers = args.workers
    if workers < 1:
        print('workers must be positive', file=sys.stderr)
        return 1
    specs = [p for p in SPECS_ROOT.glob("*/*/*") if p.is_dir() and re.fullmatch(SPEC_NUMBER_PATTERN, p.name)]
    print(f"전수 완전성 대조: {len(specs)} spec, workers {workers}", flush=True)
    if not specs:
        print('[FAIL] No specification population found')
        return 1
    errors = []
    miss = []
    vmm = []
    extra = []
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(check, sp): sp for sp in specs}
        for fu in as_completed(futs):
            r = fu.result()
            done += 1
            if r.get("error"):
                errors.append((r["spec"], r["error"]))
            else:
                if r["miss_rel"]:
                    miss.append((r["spec"], r["miss_rel"]))
                if r["ver_mismatch"]:
                    vmm.append((r["spec"], r["ver_mismatch"]))
                if r["extra_rel"]:
                    extra.append((r["spec"], r["extra_rel"]))
            if done % 200 == 0:
                print(f"  {done}/{len(specs)} (miss={len(miss)} ver={len(vmm)} err={len(errors)})", flush=True)

    print(f"\n=== 전수 완전성 결과 ({len(specs)} spec) ===")
    print(f"release 누락(FTP有/disk無): {len(miss)} spec")
    for s, m in miss[:40]:
        print(f"   {s}: Rel {m}")
    print(f"버전 불일치(disk≠FTP최종): {len(vmm)} spec")
    for s, mm in vmm[:40]:
        print(f"   {s}: {mm}")
    print(f"과잉 release(disk有/FTP無): {len(extra)} spec")
    for s, e in extra[:20]:
        print(f"   {s}: Rel {e}")
    print(f"FTP 에러(재시도 후): {len(errors)} spec")
    for s, e in errors[:20]:
        print(f"   {s}: {e}")
    if args.output is not None:
        write_atomic(args.output, json.dumps(
            {"miss": miss, "ver_mismatch": vmm, "extra": extra, "errors": errors}
        ).encode('utf-8'))
    clean = bool(specs) and not (miss or vmm or extra or errors)
    print(f"\n전수 완전성 판정: {'PASS (100% FTP 일치)' if clean else 'ISSUES'}")
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
