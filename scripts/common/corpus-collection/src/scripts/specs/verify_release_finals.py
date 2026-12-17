#!/usr/bin/env python3
"""verify_release_finals.py — WG별 Spec 수집 검증.

Spec: scripts/common/corpus-collection/docs/specs/release-aware-collection.md.
Ontology: 없음. Cycle: 없음. LLM 호출: 없음.
배경: 수집기의 공통 버전 선택으로 기대 집합을 계산한다.

검사: ① 구조(Rel-NN/ 1파일, NR 버전 loose 0) ② zip 무결성 ③ cover-page release 교차검증(샘플)
④ 완전성 샘플(re-FTP로 release final 집합 일치). 읽기 전용.

사용: python3 src/scripts/specs/verify_release_finals.py --wg RAN1 [--cover-sample 8] [--ftp-sample 5]
"""
import argparse, io, re, ssl, sys, urllib.request, zipfile, random
from pathlib import Path

from collect_release_finals import (SPEC_NUMBER_PATTERN, is_nr_version, is_release_filename,
                                    release_finals, source_headers, zip_ok)
from verify_completeness_all import disk_release_set

WORKSPACE = Path(__file__).resolve().parents[3]
SPECS_ROOT = WORKSPACE / "data" / "data_raw" / "specs"
CTX = ssl.create_default_context()


def cover_release(zippath):
    """docx 표지에서 Release N 추출. (version Vxx 우선)"""
    try:
        with zipfile.ZipFile(zippath) as z:
            docs = [n for n in z.namelist() if n.lower().endswith(".docx")]
            if not docs:
                return None
            # multi-part spec은 *_cover.docx에 정본 표지. cover 우선, 없으면 첫 docx.
            cover = [n for n in docs if "cover" in n.lower()]
            pick = cover[0] if cover else docs[0]
            with zipfile.ZipFile(io.BytesIO(z.read(pick))) as inner:
                xml = inner.read("word/document.xml").decode("utf-8", "replace")
        txt = re.sub(r"<[^>]+>", "", xml)[:6000]
        # 표지 제목 "TS NN.NNN VXX.Y.Z" 우선 (foreword의 부수 언급 회피)
        m = re.search(r"\bV(\d{1,2})\.\d+\.\d+", txt)
        if m:
            return int(m.group(1))
        m = re.search(r"Release\s+(\d{1,2})", txt)
        return int(m.group(1)) if m else None
    except Exception:
        return None


def ftp_finals(spec):
    num = spec.replace(".", "")
    series = spec.split(".")[0]
    url = f"https://www.3gpp.org/ftp/Specs/archive/{series}_series/{spec}/"
    request = urllib.request.Request(url, headers=source_headers())
    html = urllib.request.urlopen(request, context=CTX, timeout=60).read().decode("utf-8", "replace")
    vers = sorted(set(re.findall(rf"{num}-([a-z0-9]{{3}})\.zip", html, re.I)))
    finals = release_finals(vers)
    if not finals:
        raise ValueError(f'{spec}: NR release 최종본을 관측하지 못했습니다')
    return finals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wg", required=True, choices=['RAN1','RAN2','RAN3','RAN4','RAN5','TSG_RAN'])
    ap.add_argument("--cover-sample", type=int, default=8)
    ap.add_argument("--ftp-sample", type=int, default=5)
    args = ap.parse_args()
    if args.cover_sample < 0 or args.ftp_sample < 0:
        ap.error('sample 크기는 0 이상이어야 합니다')
    rng = random.Random(13)

    wgdirs = list(SPECS_ROOT.glob(f"*/{args.wg}"))
    if not wgdirs:
        print(f"✗ WG {args.wg} 없음"); sys.exit(1)
    wgdir = wgdirs[0]
    specs = sorted(p for p in wgdir.iterdir() if p.is_dir() and re.fullmatch(SPEC_NUMBER_PATTERN, p.name))

    n_spec = len(specs)
    n_files = n_relfolders = 0
    loose_issues = []      # spec 직속 loose zip
    multi_in_rel = []      # Rel-NN/ 안 파일 2개+
    no_rel = []            # Rel-NN/ 폴더 자체 없음
    bad_zip = []
    name_issues = []
    all_zips = []

    for sp in specs:
        rels = sorted(d for d in sp.iterdir() if d.is_dir() and d.name.startswith("Rel-"))
        num = sp.name.replace(".", "")
        loose = [f for f in sp.glob(f"{num}-*.zip")
                 if f.is_file() and is_nr_version(f.stem[len(num) + 1:])]
        if loose:
            loose_issues.append((sp.name, [f.name for f in loose]))
        if not rels:
            no_rel.append(sp.name)
            continue
        for rd in rels:
            zips = sorted(f for f in rd.glob("*.zip") if f.is_file())
            n_relfolders += 1
            if len(zips) != 1:
                multi_in_rel.append((sp.name, rd.name, len(zips)))
            for z in zips:
                n_files += 1
                all_zips.append((sp.name, rd.name, z))
                if (not re.fullmatch(r'Rel-\d+', rd.name)
                        or not is_release_filename(sp.name, int(rd.name[4:]), z.name)):
                    name_issues.append(f'{sp.name}/{rd.name}/{z.name}')

    print(f"=== [{args.wg}] release-final 검증 ===")
    print(f"spec: {n_spec}, Rel 폴더: {n_relfolders}, 파일: {n_files}")
    print(f"구조 이슈 — loose(spec직속): {len(loose_issues)}, Rel폴더 2+파일: {len(multi_in_rel)}, Rel폴더없음: {len(no_rel)}")
    for s in loose_issues[:5]: print(f"   loose: {s}")
    for s in multi_in_rel[:5]: print(f"   multi: {s}")
    for s in no_rel[:10]: print(f"   no-rel: {s}")

    # zip 무결성 (전수)
    for sp, rel, z in all_zips:
        if not zip_ok(z):
            bad_zip.append(f"{sp}/{rel}/{z.name}")
    print(f"zip 무결성: {n_files - len(bad_zip)}/{n_files} OK, 손상 {len(bad_zip)}")
    for b in bad_zip[:10]: print(f"   ★손상: {b}")
    print(f'spec/release 파일명 불일치: {len(name_issues)}')
    for issue in name_issues[:10]: print(f'   ★이름: {issue}')

    # cover-page release 교차검증 (샘플)
    sample = rng.sample(all_zips, min(args.cover_sample, len(all_zips)))
    cover_ok = cover_mismatch = cover_none = 0
    for sp, rel, z in sample:
        if not re.fullmatch(r'Rel-\d+', rel):
            cover_none += 1
            continue
        exp = int(rel.split("-")[1])
        cr = cover_release(z)
        if cr is None: cover_none += 1
        elif cr == exp: cover_ok += 1
        else:
            cover_mismatch += 1
            print(f"   ★cover 불일치: {sp}/{rel}/{z.name} → cover Release {cr}")
    print(f"cover 교차검증(샘플 {len(sample)}): 일치 {cover_ok}, 불일치 {cover_mismatch}, 표지없음 {cover_none}")

    # 완전성 샘플: re-FTP로 release final 집합 일치 확인
    fsample = rng.sample(specs, min(args.ftp_sample, len(specs)))
    comp_ok = comp_miss = comp_errors = 0
    for sp in fsample:
        spec = sp.name
        try:
            finals = ftp_finals(spec)
        except Exception as e:
            comp_errors += 1
            print(f"   completeness {spec}: FTP 실패 {e}"); continue
        want = {rel: [f"{spec.replace('.', '')}-{version}.zip"] for rel,version in finals.items()}
        try:
            have = {release: [filename] for release, filename in disk_release_set(sp).items()}
        except (OSError, ValueError) as exc:
            comp_errors += 1
            print(f'   completeness {spec}: 디스크 구조 오류 {exc}')
            continue
        if want != have:
            comp_miss += 1
            print(f"   ★완전성: {spec} 최종본 집합 불일치 (FTP={want}, disk={have})")
        else:
            comp_ok += 1
    print(f"완전성 교차(샘플 {len(fsample)} spec): 완비 {comp_ok}, 불일치 {comp_miss}, 조회실패 {comp_errors}")

    grade = "PASS" if n_spec and n_files and not (loose_issues or multi_in_rel or no_rel or bad_zip or name_issues or cover_mismatch or comp_miss or comp_errors) else "ISSUES"
    print(f"\n[{args.wg}] 판정: {grade}")
    return 0 if grade == 'PASS' else 1


if __name__ == "__main__":
    sys.exit(main())
