#!/usr/bin/env python3
"""download_meetings.py — 회의 원문을 검증 후 원자 승격하고 다운로드 검증 기록을 남긴다.

Spec: docs/common/process/internal_deployment_readiness.md 작업 3.
Ontology: 기존 Phase-0 source 슬롯과 aria2 목록 계약을 유지한다.
Cycle: 원본 자료 다운로드와 중단 후 재시도.
배경: 기존 파일 건너뛰기와 부분 파일 이어붙이기를 완료 판정과 분리한다.
사용: python3 scripts/common/bootstrap/download_meetings.py --wg RAN1
LLM 호출: 없음. 목록에 선언된 3GPP HTTPS 원문만 받는다.
"""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit
import zipfile

import requests
from bootstrap_runtime import Refused, bootstrap_lock

ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
sys.path.insert(0, str(ROOT / "scripts/common/common"))
import axis  # noqa: E402
import ftp_listing  # noqa: E402
from source_http import source_headers  # noqa: E402


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def checked_target(root: Path, relative: str, source: Path) -> Path:
    value = PurePosixPath(relative)
    if value.is_absolute() or ".." in value.parts:
        raise ValueError("다운로드 경로는 source 슬롯 안의 상대경로여야 한다")
    path = root / relative
    if not path.resolve().is_relative_to(source.resolve()):
        raise ValueError("다운로드가 선택 WG source 슬롯을 벗어남")
    for part in (path, *path.parents):
        if part == root:
            break
        if part.is_symlink():
            raise ValueError("다운로드 경로의 symlink를 거절함")
    return path


def read_jobs(root: Path, listing: Path, source: Path) -> list[dict]:
    rows, current = [], None
    for raw in listing.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        if not raw[0].isspace():
            parsed = urlsplit(raw.strip())
            if parsed.scheme != "https" or parsed.netloc != "www.3gpp.org" or not parsed.path.startswith("/ftp/"):
                raise ValueError("3GPP HTTPS FTP 원문 URL만 수용함")
            if parsed.fragment or parsed.username or parsed.password:
                raise ValueError("원문 URL의 fragment 또는 자격증명을 거절함")
            current = {"url": raw.strip()}
            rows.append(current)
        else:
            key, sep, value = raw.strip().partition("=")
            if current is None or not sep or key not in {"dir", "out"} or key in current:
                raise ValueError("aria2 목록의 경로 옵션이 유효하지 않음")
            current[key] = value
    jobs, targets = [], {}
    for row in rows:
        if not row.get("dir") or not row.get("out"):
            raise ValueError("aria2 목록에 dir 또는 out 누락")
        name = row["out"]
        if name in {".", ".."} or "/" in name or "\\" in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
            raise ValueError("원문 파일명에 경로 요소가 있음")
        relative = (PurePosixPath(row["dir"]) / name).as_posix()
        checked_target(root, relative, source)
        if relative in targets:
            if targets[relative] != row["url"]:
                raise ValueError("다른 원문 URL이 같은 파일 경로를 지정함")
            continue
        targets[relative] = row["url"]
        jobs.append({"url": row["url"], "path": relative})
    if not jobs:
        raise ValueError("다운로드 목록이 비었음")
    return jobs


def scope_contract(root: Path, wg: str, source: Path, jobs: list[dict]) -> dict:
    """선택 회의의 정본 목록·범위·URL/로컬 귀속을 실제 다운로드와 연결한다."""
    import prepare_inputs as prep
    scope_path = root / 'logs/common/bootstrap/scope.json'
    if not scope_path.is_file() or scope_path.is_symlink():
        raise ValueError('prepare_scope.py로 다운로드 범위를 먼저 준비한다')
    scope = json.loads(scope_path.read_text(encoding='utf-8'))
    selected = prep.selected_meetings(root, wg)
    listing = source / 'meeting_list.txt'
    if listing.is_symlink() or listing.read_bytes() != ('\n'.join(selected) + '\n').encode('utf-8'):
        raise ValueError('회의 목록이 선택 범위의 정본 목록과 다름')
    if scope.get('written', {}).get(listing.relative_to(root).as_posix()) != sha256(listing):
        raise ValueError('회의 목록 SHA가 범위 준비 검증 기록과 다름')
    # 정본화의 취소/워크숍 제외 규칙을 재구현하지 않고 실제 Phase-10을 호출한다.
    module = prep.load_module(axis.tree_path('scripts', wg=wg, phase=10) / 'core/config_loader.py',
                              f'_download_meeting_normalizer_{wg}')
    required = {name for name in selected if module.normalize_meeting_id(name, wg=wg)}
    counts = dict.fromkeys(selected, 0)
    ftp = PurePosixPath(unquote(urlsplit(axis.ftp_url(wg)).path))
    for job in jobs:
        local = Path(job['path']).relative_to(source.relative_to(root))
        if not local.parts or local.parts[0] not in counts:
            raise ValueError('다운로드 목록에 선택 범위 밖 회의가 있음')
        remote = PurePosixPath(unquote(urlsplit(job['url']).path))
        if not remote.is_relative_to(ftp):
            raise ValueError('원문 URL과 선택 WG/회의의 로컬 귀속이 다름')
        remote_local = remote.relative_to(ftp)
        mapped = remote_local.parent / ftp_listing.local_file_name(remote_local.name)
        if mapped != PurePosixPath(local.as_posix()):
            raise ValueError('원문 URL과 선택 WG/회의의 로컬 귀속이 다름')
        counts[local.parts[0]] += 1
    logs = axis.tree_path('logs', wg=wg, phase=0, root=root) / 'urls'
    inventory = ftp_listing.verify_inventory(
        logs, listing, jobs, selected, source.relative_to(root),
        axis.ftp_url(wg, trailing_slash=True), ftp_listing.meeting_folders(wg),
        lambda name: module.normalize_meeting_id(name, wg=wg))
    missing = sorted(name for name in required if not counts[name]
                     and name not in inventory['placeholder_aliases'])
    if not required or missing:
        raise ValueError(f'선택한 유효 회의의 원문 URL이 누락됨: {missing}')
    return {'scope_sha256': sha256(scope_path), 'meeting_list_sha256': sha256(listing),
            'meetings': counts, 'excluded_by_normalizer': sorted(set(selected) - required),
            'official_inventory': inventory}


def validate_archive(path: Path, filename: str) -> str:
    with path.open('rb') as stream:
        prefix = stream.read(8192).lstrip().lower()
    html = (prefix.startswith((b'<!doctype html', b'<html'))
            or (prefix.startswith(b'<?xml') and b'<html' in prefix))
    if b'directory listing /ftp/' in prefix or (html and Path(filename).suffix.lower() not in {'.html', '.htm'}):
        raise ValueError('디렉터리/오류 HTML을 회의 원문으로 승격하지 않음')
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            if not archive.infolist() or archive.testzip() is not None:
                raise ValueError("빈 ZIP 또는 CRC 불일치")
        return "zip-crc"
    if Path(filename).suffix.lower() in {".zip", ".rar", ".7z"}:
        result = subprocess.run(["7z", "t", "-y", str(path)], capture_output=True, timeout=300)
        if result.returncode:
            raise ValueError("아카이브 무결성 검사 실패")
        return "7z-test"
    return "http-length-and-sha256"


def selected_zip(outer: Path, target: Path, transport: dict) -> tuple[Path, int, str]:
    """공식 선택 ZIP의 정확한 단일 원격 멤버만 바이트로 꺼낸다."""
    temporary = None
    try:
        with zipfile.ZipFile(outer) as archive:
            entries = archive.infolist()
            if (len(entries) != 1 or entries[0].filename != transport['remote_name']
                    or entries[0].orig_filename != transport['remote_name']
                    or entries[0].is_dir() or '/' in entries[0].filename or '\\' in entries[0].filename
                    or stat.S_ISLNK(entries[0].external_attr >> 16)
                    or entries[0].flag_bits & 1 or entries[0].file_size <= 0
                    or archive.testzip() is not None):
                raise ValueError('공식 선택 ZIP의 단일 원격 멤버/CRC가 다름')
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.spectra-selected-', suffix='.part', delete=False) as stream:
                temporary = Path(stream.name)
                size, digest = 0, hashlib.sha256()
                with archive.open(entries[0]) as member:
                    for block in iter(lambda: member.read(1 << 20), b''):
                        stream.write(block); digest.update(block); size += len(block)
                stream.flush(); os.fsync(stream.fileno())
            if size != entries[0].file_size or not zipfile.is_zipfile(temporary):
                raise ValueError('선택 원문의 ZIP 형식/길이가 다름')
        if validate_archive(temporary, target.name) != 'zip-crc':
            raise ValueError('선택 원문의 ZIP CRC를 확인할 수 없음')
        with zipfile.ZipFile(temporary) as archive:
            for entry in archive.infolist():
                value = PurePosixPath(entry.filename)
                if (entry.orig_filename != entry.filename
                        or value.is_absolute() or '..' in value.parts or '\\' in entry.filename
                        or any(ord(c) < 32 or ord(c) == 127 for c in entry.filename)
                        or stat.S_ISLNK(entry.external_attr >> 16)):
                    raise ValueError('선택 원문의 해제 멤버 경로가 안전하지 않음')
        result = temporary
        temporary = None
        return result, size, digest.hexdigest()
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def download_one(root: Path, source: Path, job: dict, previous: dict | None,
                 journals: Path, *, getter=requests.get, poster=requests.post) -> dict:
    target = checked_target(root, job["path"], source)
    journal = journals / (hashlib.sha256(job["path"].encode()).hexdigest() + ".json")
    pending = json.loads(journal.read_text()) if journal.exists() else None
    if pending and any(pending.get(key) != job[key] for key in ("url", "path")):
        raise ValueError("파일별 검증 기록의 원문 신원이 달라짐")
    if previous and pending and previous != pending:
        raise ValueError("목록 검증 기록과 파일별 검증 기록이 달라짐")
    expected = previous or pending
    transport = job.get('source_transport')
    remote_name = unquote(urlsplit(job['url']).path.rsplit('/', 1)[-1], errors='strict')
    if transport:
        identity = ftp_listing.multiple_transport(job['url'], remote_name)
        if (transport != {**identity, 'listing_page_sha256': transport.get('listing_page_sha256')}
                or not re.fullmatch(r'[0-9a-f]{64}', transport.get('listing_page_sha256', ''))
                or target.name != transport['local_name']):
            raise ValueError('공식 목록에 결속된 선택 다운로드 신원이 다름')
    elif '\x7f' in remote_name:
        raise ValueError('DEL 원문의 공식 목록 선택 다운로드 증명이 없음')
    method = 'POST' if transport else 'GET'
    request_url = transport['url'] if transport else job['url']
    prepared_url = requests.Request(method, request_url).prepare().url
    if expected and any(expected.get(k) != job.get(k) for k in ('source_transport', 'name_mapping')):
        raise ValueError('기존 원문의 이름/전송 출처가 다름')
    if expected and transport:
        proof = expected.get('transport_receipt', {})
        if (proof.get('method') != 'POST' or proof.get('status') != 200
                or proof.get('final_url') != prepared_url
                or proof.get('remote_member') != remote_name
                or proof.get('outer_validation') != 'single-member-zip-crc'
                or not isinstance(proof.get('http_bytes'), int) or proof['http_bytes'] <= 0
                or not re.fullmatch(r'[0-9a-f]{64}', proof.get('http_sha256', ''))
                or proof.get('selected_bytes') != expected.get('bytes')
                or proof.get('selected_sha256') != expected.get('sha256')
                or (proof.get('content_length') is not None
                    and str(proof['http_bytes']) != str(proof['content_length']))):
            raise ValueError('기존 원문의 공식 선택 전송 검증 기록이 다름')
    if target.exists():
        if not target.is_file() or not expected or expected.get("url") != job["url"]:
            raise ValueError("검증 기록 없는 기존 원문을 덮어쓰지 않음")
        if expected.get('final_url') != prepared_url:
            raise ValueError('기존 원문의 최종 HTTP 응답 신원이 다름')
        if target.stat().st_size != expected.get("bytes") or sha256(target) != expected.get("sha256"):
            raise ValueError("완료 검증 기록과 원문이 달라짐")
        return expected
    if previous:
        raise ValueError("완료 검증 기록의 원문이 사라짐")
    if pending and pending.get('final_url') != prepared_url:
        raise ValueError('승격 대기 원문의 최종 HTTP 응답 신원이 다름')
    temporary = None
    try:
        request_args = {'stream': True, 'timeout': (30, 120),
                        'headers': {**source_headers(), 'Accept-Encoding': 'identity'},
                        'allow_redirects': False}
        if transport:
            request_args['json'] = transport['selection']
        with (poster if transport else getter)(request_url, **request_args) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError("전체 원문 HTTP 200 응답이 필요함")
            if response.url != prepared_url:
                raise ValueError('원문 최종 HTTP 응답 URL이 요청한 공식 신원과 다름')
            mime = response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
            if mime in {'text/html', 'application/xhtml+xml'} and target.suffix.lower() not in {'.html', '.htm'}:
                raise ValueError('원문 확장자와 HTTP HTML 형식이 다름')
            target.parent.mkdir(parents=True, exist_ok=True)
            checked_target(root, job["path"], source)
            # 대상과 같은 파일시스템에서 완료 바이트만 원자 승격한다.
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".spectra-download-", suffix=".part", delete=False) as stream:
                temporary = Path(stream.name)
                h, size = hashlib.sha256(), 0
                for block in response.iter_content(chunk_size=1 << 20):
                    if block:
                        stream.write(block)
                        h.update(block)
                        size += len(block)
                stream.flush()
                os.fsync(stream.fileno())
            length = response.headers.get("Content-Length")
            if not size or (length is not None and size != int(length)):
                raise ValueError("HTTP 원문 길이 불일치 또는 빈 응답")
            transport_receipt = None
            source_sha = h.hexdigest()
            if transport:
                selected, selected_size, selected_sha = selected_zip(temporary, target, transport)
                transport_receipt = {'method': 'POST', 'status': 200, 'final_url': response.url,
                    'http_bytes': size, 'http_sha256': source_sha,
                    'content_length': length, 'content_type': response.headers.get('Content-Type'),
                    'remote_member': transport['remote_name'], 'outer_validation': 'single-member-zip-crc',
                    'selected_bytes': selected_size, 'selected_sha256': selected_sha,
                    'etag': response.headers.get('ETag'), 'last_modified': response.headers.get('Last-Modified')}
                temporary.unlink(); temporary = selected
                size, source_sha, validation = selected_size, selected_sha, 'zip-crc'
            else:
                validation = validate_archive(temporary, target.name)
            record = {**job, "final_url": response.url, "bytes": size, "sha256": source_sha, "validation": validation,
                      "etag": None if transport else response.headers.get("ETag"),
                      "last_modified": None if transport else response.headers.get("Last-Modified"),
                      "retrieved_at": datetime.now(timezone.utc).isoformat()}
            if transport_receipt:
                record['transport_receipt'] = transport_receipt
            if pending:
                if any(record[key] != pending[key] for key in ("bytes", "sha256", "validation")):
                    raise ValueError("승격 대기 원문이 서버에서 변경됨")
                record = pending
            # 승격 전에 검증 기록을 동기화한다. 어느 시점에 중단되어도 다음 실행이
            # 검증된 기존 파일을 복구하거나 같은 바이트를 다시 내려받을 수 있다.
            write_manifest(journal, record)
            checked_target(root, job["path"], source)
            if target.exists():
                raise ValueError("다운로드 중 원문 경로가 생성되어 승격을 거절함")
            os.link(temporary, target)  # 기존 파일에 대한 덮어쓰기를 원자적으로 거절한다.
            temporary.unlink()
            temporary = None
            sync_directory(target.parent)
            return record
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_manifest(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def failure_record(job: dict, exc: Exception) -> dict:
    """재시도 판단에 필요한 종류만 남긴다. 예외 본문·요청 헤더는 저장하지 않는다."""
    record = {"path": job["path"], "reason": type(exc).__name__}
    if isinstance(exc, requests.HTTPError):
        status = getattr(exc.response, "status_code", None)
        if type(status) is int and 100 <= status <= 599:
            record["http_status"] = status
            record["kind"] = (f"http_{status}" if status in (401, 403, 429) else
                              "http_5xx" if status >= 500 else "http_other")
        else:
            record["kind"] = "http_unclassified"
    elif isinstance(exc, requests.Timeout):
        record["kind"] = "timeout"
    elif isinstance(exc, requests.exceptions.SSLError):
        record["kind"] = "tls"
    elif isinstance(exc, requests.ConnectionError):
        record["kind"] = "connection"
    elif isinstance(exc, OSError):
        record["kind"] = "io"
    elif isinstance(exc, (ValueError, zipfile.BadZipFile)):
        record["kind"] = "validation"
    else:
        record["kind"] = "other"
    return record


def download(root: Path, wg: str, *, workers: int = 20, getter=requests.get, poster=requests.post) -> dict:
    if workers < 1:
        raise ValueError("workers는 양수여야 함")
    source = axis.tree_path("corpus", wg=wg, doc_type="meetings", slot="source", root=root)
    logs = axis.tree_path("logs", wg=wg, phase=0, root=root) / "urls"
    listing = logs / "urls_aria2.txt"
    receipt = logs / "downloads.json"
    jobs = read_jobs(root, listing, source)
    scope = scope_contract(root, wg, source, jobs)
    for job in jobs:
        for field, table in (('source_transport', 'special_downloads'), ('name_mapping', 'name_mappings')):
            if job['path'] in scope['official_inventory'][table]:
                job[field] = scope['official_inventory'][table][job['path']]
    listing_hash = sha256(listing)
    document = json.loads(receipt.read_text()) if receipt.exists() else {
        "wg": wg, "listing_sha256": listing_hash, "scope": scope, "files": {}, "complete": False}
    if document.get("wg") != wg or document.get("listing_sha256") != listing_hash or document.get('scope') != scope:
        raise ValueError("다운로드 범위 또는 URL 목록이 완료 검증 기록과 다름")
    document["total_files"] = len(jobs)
    document["complete"] = False
    write_manifest(receipt, document)
    failures = []
    # 매 파일은 download_one의 SHA 검증 기록을 먼저 동기화한다. 집계는 크기가
    # 두 배가 될 때와 종료할 때만 저장해 수만 원문의 누적 재직렬화를 막는다.
    # 집계 저장 전에 중단돼도 download_one이 파일별 검증 기록·실제 바이트를
    # 대조해 추가 HTTP 없이 복구하며, 불일치한 원문은 계속 거절한다.
    checkpoint_at = max(workers, 2 * len(document["files"]))
    finished = False
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            # Keep one active task per worker and one queued task per worker;
            # a large meeting range must not allocate a Future for every file.
            queue = iter(jobs)
            pending = {}
            def fill_queue():
                while len(pending) < 2 * workers:
                    job = next(queue, None)
                    if job is None:
                        break
                    future = pool.submit(download_one, root, source, job,
                        document["files"].get(job["path"]), logs / "file-receipts", getter=getter, poster=poster)
                    pending[future] = job
            fill_queue()
            while pending:
                completed, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in completed:
                    job = pending.pop(future)
                    try:
                        document["files"][job["path"]] = future.result()
                    except Exception as exc:
                        failures.append(failure_record(job, exc))
                    if len(document["files"]) >= checkpoint_at:
                        write_manifest(receipt, document)
                        checkpoint_at = 2 * len(document["files"])
                fill_queue()
        if scope_contract(root, wg, source, jobs) != scope or sha256(listing) != listing_hash:
            raise ValueError('다운로드 중 공식 목록/범위 신원이 바뀜')
        finished = True
    finally:
        document["failures"] = failures
        document["complete"] = finished and not failures and len(document["files"]) == len(jobs)
        write_manifest(receipt, document)
    if not document["complete"]:
        raise ValueError(f"회의 원문 다운로드 미완료 {len(failures)}개; 검증 기록에서 경로 확인")
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wg", required=True, choices=axis.wgs_in(("RAN",)))
    parser.add_argument("--workers", type=int, default=20,
                        help="동시 다운로드 수. 기존 Phase-0 aria2 설정과 같은 기본 20")
    args = parser.parse_args()
    try:
        with bootstrap_lock(ROOT):
            result = download(ROOT, args.wg, workers=args.workers)
    except (ValueError, OSError, Refused) as exc:
        print(f"[FAIL] {exc if isinstance(exc, ValueError) else type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"[PASS] {args.wg}: 원문 {len(result['files'])}개 다운로드/해시 검증")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
