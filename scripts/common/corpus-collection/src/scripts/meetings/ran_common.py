#!/usr/bin/env python3
"""
3GPP RAN WG 회의문서 URL 수집 공통 모듈

RAN2~RAN5 회의문서(Docs, Report) URL을 수집하여 aria2c 입력 파일을 생성한다.
각 WG별 스크립트에서 설정값만 지정하여 사용.
"""

import re
import sys
import time
import os
import tempfile
import requests
import zipfile
from pathlib import Path
from bs4 import BeautifulSoup
from urllib.parse import urljoin, unquote, urlsplit, parse_qsl

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(WORKSPACE_ROOT.parent / "common"))
from source_http import source_headers  # noqa: E402


def _get_tsg_group(wg_name):
    """WG → TSG 그룹 매핑 (common.py와 동일)."""
    if wg_name in {'RAN1','RAN2','RAN3','RAN4','RAN5'}: return 'tsg_ran'
    if wg_name in {'TSG_RAN'}: return 'plenary'
    raise ValueError(f"Unknown WG: {wg_name}")

# Request settings
TIMEOUT = 30
RETRY_COUNT = 3
DELAY_BETWEEN_REQUESTS = 0.5


def write_text_atomic(path, content):
    """출력을 완성한 임시 파일로 교체합니다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix=f'.{path.name}.', delete=False) as f:
            tmp = Path(f.name)
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def fetch_directory_listing(url, retry=RETRY_COUNT):
    """Fetch and parse HTML directory listing"""
    headers = source_headers()
    for attempt in range(retry):
        try:
            response = requests.get(url, headers=headers, timeout=TIMEOUT)
            if response.status_code in (404, 403):
                raise RuntimeError(f'HTTP {response.status_code} listing unavailable: {url}')
            response.raise_for_status()
            return response.text
        except requests.exceptions.Timeout:
            if attempt < retry - 1:
                time.sleep(2)
            else:
                raise RuntimeError(f'Listing request timed out: {url}')
        except requests.exceptions.RequestException as e:
            print(f"  → Error: {e}")
            if attempt < retry - 1:
                time.sleep(2)
            else:
                raise RuntimeError(f'Listing request failed: {url}') from e
    raise RuntimeError(f'No listing request attempted: {url}')


def generate_meeting_list(base_url, prefix, start_num):
    """
    FTP 디렉토리에서 회의 폴더 목록을 자동 생성.

    Args:
        base_url: FTP WG 디렉토리 URL
        prefix: 폴더 접두사 (예: TSGR2_)
        start_num: 시작 회의번호

    Returns:
        list of meeting folder names
    """
    print(f"Fetching meeting list from: {base_url}")
    html = fetch_directory_listing(base_url)
    if not html:
        print("✗ Failed to fetch FTP directory")
        return []

    soup = BeautifulSoup(html, 'html.parser')
    meetings = []

    for link in soup.find_all('a'):
        href = link.get('href', '')
        folder = href.rstrip('/').split('/')[-1]

        if not folder.startswith(prefix):
            continue

        # 회의번호 추출: TSGR2_99bis_Montreal → 99
        # RAN5 특수: TSGR5__100 (더블 언더스코어)
        match = re.match(rf'{re.escape(prefix)}_?(\d+)', folder)
        if not match:
            continue

        num = int(match.group(1))
        if num < start_num:
            continue

        if 'cancel' in folder.lower():
            continue

        meetings.append(folder)

    def sort_key(name):
        m = re.match(rf'{re.escape(prefix)}_?(\d+)', name)
        return int(m.group(1)) if m else 0

    meetings.sort(key=sort_key)
    print(f"Found {len(meetings)} meetings (from #{start_num})")
    return meetings


def save_meeting_list(meetings, meeting_list_path, wg_name, base_url, start_num):
    """meeting_list.txt 저장"""
    meeting_list_path.parent.mkdir(parents=True, exist_ok=True)
    content = (f"{wg_name} Meetings (from #{start_num})\nSource: {base_url}\n"
               f"Total: {len(meetings)} meetings\n" + "=" * 50 + "\n\n"
               + ''.join(m + '\n' for m in meetings))
    write_text_atomic(meeting_list_path, content)
    print(f"Saved meeting list to: {meeting_list_path}")


def collect_files_recursively(url, local_dir, depth=0, max_depth=5):
    """Recursively collect all files from a directory and its subdirectories"""
    if depth > max_depth:
        raise RuntimeError(f'Listing exceeds declared recursion depth: {url}')

    indent = "  " * depth
    print(f"{indent}Scanning: {url}")

    html = fetch_directory_listing(url)
    if not html:
        raise RuntimeError(f'Empty listing response: {url}')

    soup = BeautifulSoup(html, 'html.parser')
    all_files = []

    for link in soup.find_all('a'):
        href = link.get('href')
        if not href or href == '../' or href.startswith('?'):
            continue

        if href.startswith('http') and not href.startswith('https://www.3gpp.org/ftp/'):
            continue

        full_url = urljoin(url, href)

        if not full_url.startswith('https://www.3gpp.org/ftp/'):
            continue

        parsed = urlsplit(full_url)
        parent = urlsplit(url)
        if (parsed.scheme, parsed.netloc) != (parent.scheme, parent.netloc):
            continue
        if not parsed.path.startswith(parent.path.rstrip('/') + '/'):
            continue
        item_name = unquote(parsed.path.rstrip('/').rsplit('/', 1)[-1])
        if (item_name in ('', '.', '..') or '/' in item_name or '\\' in item_name
                or any(ord(c) < 32 for c in item_name)):
            raise ValueError('FTP 항목의 저장 이름이 올바르지 않습니다')

        row = link.find_parent('tr')
        icons = row.find_all('img') if row else []
        cells = row.find_all('td', recursive=False) if row else []
        directory_icon = any(
            urlsplit(icon.get('src', '')).path.endswith('/geticon.axd')
            and parse_qsl(urlsplit(icon.get('src', '')).query, keep_blank_values=True) == [('file', '')]
            for icon in icons)
        if parsed.path.endswith('/') or (directory_icon and cells and not cells[-1].get_text(strip=True)):
            subdir_local = Path(local_dir) / item_name
            if not subdir_local.resolve().is_relative_to(Path(local_dir).resolve()):
                raise ValueError('FTP 하위 폴더가 저장 디렉토리 밖을 가리킵니다')
            print(f"{indent}  → Found subdirectory: {item_name}")
            sub_files = collect_files_recursively(full_url.rstrip('/')+'/', str(subdir_local), depth + 1, max_depth)
            all_files.extend(sub_files)
        else:
            all_files.append({
                'url': full_url,
                'dir': local_dir,
                'filename': item_name
            })

    time.sleep(DELAY_BETWEEN_REQUESTS)
    return all_files


def write_aria2_input_file(files, output_file):
    """Write aria2c input file"""
    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    print(f"\nWriting aria2c input file: {output_file}")
    print(f"Total files to download: {len(files)}")

    content = ''.join(f"{item['url']}\n  dir={item['dir']}\n  out={item['filename']}\n"
                      for item in files)
    write_text_atomic(output_file, content)

    print(f"✓ Successfully wrote {len(files)} file entries")
    print("\nTo start downloading, run:")
    print(f"  aria2c -j 16 -x 4 -s 4 --continue=true -i {output_file}")


def rebase_meeting_directory(value, workspace_root, base_dir):
    """Bind historic aria2 directories to this collection workspace and WG."""
    match = re.search(r'(data/data_raw/.+)$', value)
    candidate = Path(workspace_root) / (match.group(1) if match else value)
    if not candidate.resolve().is_relative_to(Path(base_dir).resolve()):
        raise ValueError('aria2c 저장 디렉토리가 해당 WG의 회의 경로 밖을 가리킵니다')
    return candidate


def parse_meeting_aria2_input(path, workspace_root, base_dir):
    """Read complete producer URL/dir/out triples; reject skipped or colliding rows."""
    lines = [line for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]
    if not lines or len(lines) % 3:
        raise ValueError('aria2c 입력은 비어 있지 않은 URL/dir/out 묶음이어야 합니다')
    expected, targets = [], set()
    for offset in range(0, len(lines), 3):
        url, directory, output = lines[offset:offset + 3]
        parsed = urlsplit(url)
        if (url != url.strip() or parsed.scheme != 'https' or parsed.netloc != 'www.3gpp.org'
                or not parsed.path.startswith('/ftp/') or any(ord(c) < 32 for c in url)
                or not directory.startswith('  dir=') or not output.startswith('  out=')):
            raise ValueError('잘못된 aria2c URL/dir/out 묶음입니다')
        destination = rebase_meeting_directory(directory[6:], workspace_root, base_dir)
        filename = output[6:]
        if (not filename or filename in ('.', '..') or '/' in filename or '\\' in filename
                or any(ord(c) < 32 for c in filename)):
            raise ValueError('잘못된 aria2c 출력 이름입니다')
        full_path = destination / filename
        identity = full_path.resolve()
        if not identity.is_relative_to(Path(base_dir).resolve()) or identity in targets:
            raise ValueError('aria2c 출력 경로가 WG 밖을 가리키거나 중복됩니다')
        targets.add(identity)
        expected.append({'url': url, 'dir': str(destination), 'filename': filename, 'full_path': full_path})
    return expected


def check_missing_meeting_files(expected_files):
    """Require nonempty regular files, and CRC-readable ZIP based containers."""
    missing, found = [], 0
    for item in expected_files:
        path = Path(item['full_path'])
        try:
            available = path.is_file() and not path.is_symlink() and path.stat().st_size > 0
            if available and path.suffix.lower() in {'.zip', '.docx', '.xlsx', '.pptx'}:
                with zipfile.ZipFile(path) as archive:
                    available = bool(archive.infolist()) and archive.testzip() is None
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, NotImplementedError):
            available = False
        if available:
            found += 1
        else:
            missing.append(item)
    return missing, found


def analyze_missing_meeting_files(wg, urls_file, workspace_root, base_dir, output_file):
    """Publish a fresh retry list only after complete input validation."""
    try:
        expected = parse_meeting_aria2_input(urls_file, workspace_root, base_dir)
        missing, found = check_missing_meeting_files(expected)
        write_aria2_input_file(missing, output_file)
    except (OSError, ValueError) as exc:
        print(f'[FAIL] {wg} missing-file analysis: {exc}')
        return 1
    print(f'{wg}: expected={len(expected)}, available={found}, retry={len(missing)}')
    return 0


def run_collector(config):
    """
    메인 실행 함수.

    config = {
        'wg_name': 'RAN2',
        'base_url': 'https://www.3gpp.org/ftp/tsg_ran/WG2_RL2/',
        'prefix': 'TSGR2_',
        'start_num': 99,
        'folders': ['Docs', 'Report'],
    }
    """
    wg_name = config['wg_name']
    base_url = config['base_url']
    prefix = config['prefix']
    start_num = config['start_num']
    folders = config['folders']

    base_dir = WORKSPACE_ROOT / "data" / "data_raw" / "meetings" / _get_tsg_group(wg_name) / wg_name
    meeting_list_path = base_dir / "meeting_list.txt"
    output_file = WORKSPACE_ROOT / "logs" / "meetings" / _get_tsg_group(wg_name) / wg_name / "urls" / "urls_aria2.txt"

    print("=" * 70)
    print(f"3GPP {wg_name} Meeting Document URL Collector")
    print("=" * 70)

    # 1. 회의 목록 생성
    try:
        meetings = generate_meeting_list(base_url, prefix, start_num)
    except RuntimeError as exc:
        write_aria2_input_file([], output_file)
        print(f'[FAIL] {exc}')
        return 1
    if not meetings:
        # 0파일 분기와 같은 이유로 지난 목록을 빈 목록으로 덮고 실패로 돌려준다.
        write_aria2_input_file([], output_file)
        print("✗ No meetings found!")
        return 1

    save_meeting_list(meetings, meeting_list_path, wg_name, base_url, start_num)

    # 2. 각 회의별 URL 수집
    all_files = []
    collection_errors = []
    total = len(meetings)

    for idx, meeting in enumerate(meetings, 1):
        print(f"\n[{idx}/{total}] Processing: {meeting}")
        print("-" * 70)

        meeting_dir = base_dir / meeting
        meeting_dir.mkdir(parents=True, exist_ok=True)

        for folder in folders:
            print(f"\n  Folder: {folder}/")
            folder_url = urljoin(base_url, f"{meeting}/{folder}/")
            local_dir = meeting_dir / folder
            local_dir.mkdir(parents=True, exist_ok=True)

            try:
                files = collect_files_recursively(folder_url, str(local_dir))
            except RuntimeError as exc:
                collection_errors.append(str(exc))
                print(f'[FAIL] {exc}')
                continue

            if files:
                print(f"  → Total files collected from {folder}: {len(files)}")
                all_files.extend(files)
            else:
                print(f"  → No files found in {folder}/")

        time.sleep(DELAY_BETWEEN_REQUESTS)

    # 3. aria2c 입력 파일 생성
    if collection_errors:
        write_aria2_input_file([], output_file)
        print(f'[FAIL] Incomplete listing: {len(collection_errors)} folders failed')
        return 1
    if all_files:
        write_aria2_input_file(all_files, output_file)
        print(f"\n{'=' * 70}")
        print(f"✓ {wg_name}: {len(all_files)} files from {total} meetings")
        print(f"{'=' * 70}\n")
        return 0
    else:
        # 지난 실행의 목록이 남아 있으면 뒤 단계가 그것을 이번 결과로 읽고 내려받는다.
        # 빈 목록으로 덮어 이번 실행의 결과(0건)를 그대로 남긴 뒤 실패로 돌려준다.
        write_aria2_input_file([], output_file)
        print(f"\n⚠ No files collected for {wg_name}")
        return 1
