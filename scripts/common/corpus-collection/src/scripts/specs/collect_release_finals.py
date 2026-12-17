#!/usr/bin/env python3
"""collect_release_finals.py — release별 Spec 선택과 수집.

Spec: scripts/common/corpus-collection/docs/specs/release-aware-collection.md.
Ontology: 없음. Cycle: 없음. LLM 호출: 없음.
배경: 수집기와 검증기가 같은 버전 선택 기준을 공유한다.

각 spec의 3GPP FTP archive를 열거하여 조회 시점에 가장 높은 버전 1개를
release별(Rel-15 이후)로 선택하고
`data/data_raw/specs/{tsg}/{WG}/{spec}/Rel-NN/{spec}-{ver}.zip` 로 수집한다.

버전 접미사 {X}{Y}{Z}는 base-36: X=release(f=15..j=19..), YZ=minor/editorial.
대소문자를 통일한 버전 접미사를 사전순으로 비교하여 release별 최신본을 고른다.
이 선택은 FTP에 올라온 버전 기준이며 규격의 동결 상태를 판정하지 않는다.
letter < f (Rel-14 이하, pre-NR)는 제외.

사용:
    python3 src/scripts/specs/collect_release_finals.py --specs 38.331 38.133
    python3 src/scripts/specs/collect_release_finals.py --wg RAN1
"""
import argparse, csv, io, os, re, ssl, sys, tempfile, time, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(WORKSPACE.parent / "common"))
from source_http import source_headers  # noqa: E402

SPECS_ROOT = WORKSPACE / "data" / "data_raw" / "specs"
INDEX_CSV = WORKSPACE / "data" / "data_raw" / "specs" / "spec_release_index.csv"
CTX = ssl.create_default_context()
MIN_RELEASE = 15  # Rel-15 (NR 시작) 이후만
NON_VERSION_TOKENS = {"sdl"}  # 별도 SDL 다이어그램 패키지
SPEC_NUMBER_PATTERN = r"\d{2}\.\d{3}(?:-\d+)*"

INDEX_FIELDS = ["spec_number", "release", "version", "filename", "rel_path",
                "ftp_url", "size_bytes", "zip_ok", "status"]


def b36(c):
    return int(c, 36)


def archive_url(spec):
    series = spec.split(".")[0]
    return f"https://www.3gpp.org/ftp/Specs/archive/{series}_series/{spec}/"


def _fetch(url, timeout, retries=3):
    """요청 실패 시 대기 시간을 선형으로 늘려 재시도한다."""
    headers = source_headers()
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), context=CTX, timeout=timeout
            ) as response:
                return response.read()
        except Exception as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise last


def list_versions(spec):
    """FTP archive에서 {specnum}-{XYZ}.zip 버전 접미사 전체 반환."""
    num = spec.replace(".", "")
    html = _fetch(archive_url(spec), 60).decode("utf-8", "replace")
    return sorted(set(re.findall(rf"{re.escape(num)}-([a-z0-9]{{3}})\.zip", html, re.I)),
                  key=str.lower)



def is_nr_version(version):
    """3자리 base-36 버전이며 NR release 범위인 접미사만 선택한다."""
    return (isinstance(version, str)
            and re.fullmatch(r"[a-z0-9]{3}", version, re.I | re.ASCII) is not None
            and version.lower() not in NON_VERSION_TOKENS
            and b36(version[0]) >= MIN_RELEASE)


def release_finals(versions):
    """release letter(>=f) 그룹별 최종본(접미사) 반환 → {relnum: suffix}."""
    finals = {}
    for v in versions:
        if not is_nr_version(v):
            continue
        letter = v[0].lower()
        if letter not in finals or v.lower() > finals[letter].lower():
            finals[letter] = v
    return {b36(k): v for k, v in finals.items()}


def find_spec_dir(spec, wg=None):
    """선택한 WG 안에서 유일한 규격 폴더를 찾고 모호한 입력은 거절한다."""
    if wg is not None and wg not in {'RAN1', 'RAN2', 'RAN3', 'RAN4', 'RAN5', 'TSG_RAN'}:
        raise ValueError('지원하는 WG를 지정해야 합니다')
    pattern = f"*/{wg}/{spec}" if wg is not None else f"*/*/{spec}"
    hits = sorted(path for path in SPECS_ROOT.glob(pattern) if path.is_dir())
    if len(hits) > 1:
        raise ValueError(f'{spec}: 규격 폴더가 여러 개입니다. --wg로 소유 WG를 지정하고 중복 경로를 확인하세요')
    return hits[0] if hits else None


def write_atomic(dest, data):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=f'.{dest.name}.',
                                         delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if dest.exists():
            os.chmod(tmp, dest.stat().st_mode & 0o777)
        os.replace(tmp, dest)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def download(url, dest):
    data = _fetch(url, 120)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if not any(not member.is_dir() for member in z.infolist()):
            raise zipfile.BadZipFile('ZIP에 문서 멤버가 없습니다')
        bad = z.testzip()
        if bad is not None:
            raise zipfile.BadZipFile(f'CRC 검사 실패: {bad}')
    write_atomic(dest, data)
    return len(data)


def zip_ok(path):
    try:
        with zipfile.ZipFile(path) as z:
            return any(not member.is_dir() for member in z.infolist()) and z.testzip() is None
    except Exception:
        return False


def is_release_filename(spec, release, filename):
    """Bind a version archive name to its specification and release directory."""
    match = re.fullmatch(rf'{re.escape(spec.replace(".", ""))}-([a-z0-9]{{3}})\.zip',
                         filename, re.I | re.ASCII)
    return bool(match and is_nr_version(match[1]) and b36(match[1][0]) == release)


def collect_spec(spec, wg=None):
    """선택한 WG의 spec 1개를 수집하고 인덱스 행을 반환한다."""
    rows = []
    num = spec.replace(".", "")
    spec_dir = find_spec_dir(spec, wg=wg)
    if spec_dir is None:
        print(f"  ✗ {spec}: 현재 위치 없음 — skip", flush=True)
        return rows
    try:
        versions = list_versions(spec)
    except Exception as e:
        print(f"  ✗ {spec}: FTP 실패 {e}", flush=True)
        return rows
    finals = release_finals(versions)
    if not finals:
        print(f"  ✗ {spec}: Rel-15+ 버전 없음", flush=True)
        return rows

    # 기존 loose 파일 (spec_dir 직속) 인덱스 — 이동 재사용
    loose = {p.name: p for p in spec_dir.glob(f"{num}-*.zip")
             if p.is_file() and is_nr_version(p.stem[len(num) + 1:])}

    print(f"  {spec} ({spec_dir.relative_to(SPECS_ROOT)}): {len(finals)} release final", flush=True)
    for rel in sorted(finals):
        suffix = finals[rel]
        fname = f"{num}-{suffix}.zip"
        reldir = spec_dir / f"Rel-{rel}"
        dest = reldir / fname
        ftp = f"{archive_url(spec)}{fname}"
        status = ""
        # 같은 release 폴더에 다른 최종본이 이미 있으면 새 판을 곁에 두지 않는다(release 별 최종본 1개).
        # 옛 판을 지우지도 않는다. 판 교체는 사람이 확인한 뒤 따로 한다.
        others = sorted(p.name for p in reldir.glob(f"{num}-*.zip")
                        if p.name != fname
                        and re.fullmatch(rf"{re.escape(num)}-[a-z0-9]{{3}}\.zip", p.name, re.I)
                        ) if reldir.is_dir() else []
        if not dest.exists() and others:
            print(f"     ✗ Rel-{rel} {fname}: 다른 최종본 {len(others)}개가 이미 있다 — 받지 않음", flush=True)
            rows.append([spec, f"Rel-{rel}", suffix, fname,
                         str(dest.relative_to(WORKSPACE)), ftp, 0, False, "other_final_present"])
            continue
        if dest.exists():
            status = "exists"
        elif fname in loose:
            reldir.mkdir(parents=True, exist_ok=True)
            loose[fname].rename(dest)
            status = "moved-from-loose"
        else:
            try:
                download(ftp, dest)
                status = "downloaded"
            except Exception as e:
                print(f"     ✗ Rel-{rel} {fname}: 다운 실패 {e}", flush=True)
                rows.append([spec, f"Rel-{rel}", suffix, fname,
                             str(dest.relative_to(WORKSPACE)), ftp, 0, False, "download_failed"])
                continue
        ok = zip_ok(dest)
        size = dest.stat().st_size
        flag = "✓" if ok else "★손상"
        print(f"     {flag} Rel-{rel}: {fname} ({size}B) [{status}]", flush=True)
        rows.append([spec, f"Rel-{rel}", suffix, fname,
                     str(dest.relative_to(WORKSPACE)), ftp, size, ok, status])
        time.sleep(0.1)

    # 선택된 최종본만 Rel-NN으로 이동한다. 다른 판본은 이전 결과의 재현에
    # 쓰일 수 있으므로 원래 위치에 보존한다.
    return rows


def load_index():
    if INDEX_CSV.exists():
        with open(INDEX_CSV, encoding="utf-8") as f:
            return {(r["spec_number"], r["release"]): r for r in csv.DictReader(f)}
    return {}


# 폴더에 그 파일이 있는 처리 결과. 이 밖의 행(다운로드 실패 · 다른 최종본 있음)은 폴더에 없는
# 파일 이름을 담으므로 같은 (spec, release) 의 기존 행을 덮지 않고, 기존 행이 없을 때만 남긴다.
ON_DISK_STATUSES = {"exists", "moved-from-loose", "downloaded"}


def save_index(existing, new_rows):
    merged = dict(existing)
    for row in new_rows:
        rec = dict(zip(INDEX_FIELDS, row))
        key = (rec["spec_number"], rec["release"])
        if rec["status"] in ON_DISK_STATUSES or key not in merged:
            merged[key] = rec
    f = io.StringIO(newline='')
    w = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
    w.writeheader()
    for k in sorted(merged):
        w.writerow(merged[k])
    write_atomic(INDEX_CSV, f.getvalue().encode('utf-8'))


def main():
    ap = argparse.ArgumentParser(description="release별 spec 최종본 수집")
    ap.add_argument("--specs", nargs="*", help="spec 번호 (예: 38.331 38.133)")
    ap.add_argument("--wg", choices=['RAN1', 'RAN2', 'RAN3', 'RAN4', 'RAN5', 'TSG_RAN'],
                    help="WG 전체 (예: RAN1) — 해당 WG 디스크 spec 전부")
    ap.add_argument("--workers", type=int, default=6, help="spec 단위 병렬 워커 (기본 6)")
    args = ap.parse_args()
    if args.workers < 1:
        ap.error('--workers는 양수여야 합니다')

    specs = []
    if args.specs:
        specs = args.specs
    elif args.wg:
        wgdirs = list(SPECS_ROOT.glob(f"*/{args.wg}"))
        for wd in wgdirs:
            specs += [p.name for p in wd.iterdir()
                      if p.is_dir() and re.fullmatch(SPEC_NUMBER_PATTERN, p.name)]
    else:
        ap.error("--specs 또는 --wg 필요")

    specs = sorted(set(specs))
    if not specs or any(re.fullmatch(SPEC_NUMBER_PATTERN, s) is None for s in specs):
        ap.error('수집할 spec 번호가 없거나 번호 형식이 올바르지 않습니다')
    print(f"대상 spec: {len(specs)}, workers: {args.workers}", flush=True)
    rows = []
    failed_specs = 0
    if args.workers <= 1:
        for spec in specs:
            try:
                result = collect_spec(spec, wg=args.wg)
                rows += result
                failed_specs += int(not result)
            except Exception as e:
                print(f"  ✗ {spec}: 예외 {e}", flush=True)
                failed_specs += 1
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(collect_spec, s, wg=args.wg): s for s in specs}
            done = 0
            for fu in as_completed(futs):
                try:
                    result = fu.result()
                    rows += result
                    failed_specs += int(not result)
                except Exception as e:
                    print(f"  ✗ {futs[fu]}: 예외 {e}", flush=True)
                    failed_specs += 1
                done += 1
                if done % 25 == 0:
                    print(f"  [{done}/{len(specs)} spec 처리]", flush=True)
    existing = load_index()
    save_index(existing, rows)
    ok = sum(1 for r in rows if r[7])
    print(f"\n처리 결과: {len(rows)} release-final 행, zip_ok {ok}/{len(rows)}, 실패 spec {failed_specs}", flush=True)
    print(f"인덱스: {INDEX_CSV}", flush=True)
    return 1 if failed_specs or ok != len(rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
