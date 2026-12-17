"""Pinned, bounded source selections shared by incremental collection CLIs."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import time
from urllib.parse import unquote, urlsplit

if __package__:
    from .source_http import describe_request_failure, describe_response_failure, source_headers
else:
    from source_http import describe_request_failure, describe_response_failure, source_headers

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_SELECTION_BYTES = 256 * 1024 * 1024
MAX_SELECTION_FILES = 256


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_pin(value):
    _require(isinstance(value, dict), "source pin must be an object")
    _require(type(value.get("bytes")) is int and 0 < value["bytes"] <= MAX_FILE_BYTES,
             "source pin requires a positive bounded byte size")
    _require(isinstance(value.get("sha256"), str) and
             re.fullmatch(r"[0-9a-f]{64}", value["sha256"]),
             "source pin requires a lowercase SHA256")
    return value


def _relative(value):
    _require(isinstance(value, str) and value and "\\" not in value and
             not {".", "..", ""}.intersection(value.split("/")),
             "selected source path must be a canonical relative path")
    path = PurePosixPath(value)
    _require(not path.is_absolute() and str(path) == value and
             not any(ord(c) < 32 for c in value), "invalid selected source path")
    return path


def load_meeting_sources(path, *, wg, meeting, base_url):
    """Validate the complete selection before any network access or writes."""
    path = Path(path)
    _require(path.is_file() and not path.is_symlink(), "source manifest must be a regular file")
    _require(path.stat().st_size <= 1024 * 1024, "source manifest exceeds 1 MiB")
    data = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(data, dict) and data.get("schema") == 1 and
             data.get("scope") == "selected_files", "unsupported source selection schema")
    _require(isinstance(wg, str) and re.fullmatch(r"RAN[1-5]", wg) and isinstance(meeting, str) and
             re.fullmatch(rf"TSGR{wg[-1]}_+\d+[A-Za-z0-9_-]*", meeting) and data.get("wg") == wg and
             data.get("meeting") == meeting and meeting.startswith(f"TSGR{wg[-1]}_"),
             "source manifest WG/meeting identity differs from the requested target")
    base = urlsplit(base_url)
    _require(base.scheme == "https" and base.netloc == "www.3gpp.org" and
             not base.query and not base.fragment, "selected sources require official verified HTTPS")
    prefix = unquote(base.path).rstrip("/") + "/" + meeting + "/"
    rows = data.get("files")
    _require(isinstance(rows, list) and 1 <= len(rows) <= MAX_SELECTION_FILES,
             "source manifest needs a nonempty bounded files list")
    seen = set()
    for row in rows:
        validate_pin(row)
        relative = str(_relative(row.get("path")))
        _require(relative not in seen, "duplicate selected source path")
        seen.add(relative)
        parsed = urlsplit(row.get("url", ""))
        _require(parsed.scheme == "https" and parsed.netloc == "www.3gpp.org" and
                 not parsed.query and not parsed.fragment and unquote(parsed.path) == prefix + relative,
                 "selected source URL differs from its meeting-relative identity")
    _require(sum(row["bytes"] for row in rows) <= MAX_SELECTION_BYTES,
             "selected source download exceeds the total byte limit")
    return data


def validate_archive_pins(value, *, specs=None):
    """Pin exactly named archive versions while retaining ordinary latest-mode defaults."""
    _require(isinstance(value, dict), "pinned_archives must be an object")
    if not value:
        return {}
    _require(len(value) <= MAX_SELECTION_FILES, "too many pinned archives")
    for number, row in value.items():
        _require(isinstance(number, str) and re.fullmatch(r"\d{2}\.\d{3}(?:-\d+)?", number),
                 "pinned archive key must be a spec number")
        _require(specs is None or number in specs, "pinned archive is outside the selected specs")
        validate_pin(row)
        _require(isinstance(row.get("filename"), str) and re.fullmatch(
            re.escape(number.replace(".", "")) + r"-[a-z0-9]+\.zip", row["filename"], re.I),
            "pinned archive filename differs from its spec identity")
    _require(sum(row["bytes"] for row in value.values()) <= MAX_SELECTION_BYTES,
             "pinned archives exceed the total byte limit")
    return value


def verify_file(path, pin):
    validate_pin(pin)
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size != pin["bytes"]:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == pin["sha256"]


class _IncompleteTransfer(ValueError):
    """A temporary HTTP status or a body that ended before the expected size."""


def download_verified(session, url, destination, pin, *, timeout=120, attempts=1):
    """Publish a bounded official response after checking the decoded bytes and SHA."""
    from requests import Request, exceptions as http_errors

    validate_pin(pin)
    _require(type(attempts) is int and 1 <= attempts <= 3, "source download attempts must be between 1 and 3")
    parsed = urlsplit(url)
    _require(parsed.scheme == "https" and parsed.netloc == "www.3gpp.org" and
             not parsed.query and not parsed.fragment, "selected download requires official HTTPS")
    headers = source_headers()
    expected_url = Request("GET", url).prepare().url
    destination = Path(destination)
    _require(not destination.is_symlink(), "selected download destination is a symlink")
    # Inspect ancestors before mkdir/open, including a symlinked existing parent.
    for parent in destination.parents:
        _require(not parent.is_symlink(), "selected download path contains a symlink")
    destination.parent.mkdir(parents=True, exist_ok=True)
    expected_bytes, expected_sha = pin["bytes"], pin["sha256"]
    for attempt in range(1, attempts + 1):
        temporary = None
        try:
            with session.get(url, headers=headers, timeout=timeout, stream=True, verify=True,
                             allow_redirects=False) as response:
                _require(response.url == expected_url, "selected source response URL differs from the requested URL")
                status = response.status_code
                if status in (408, 429) or 500 <= status < 600:
                    raise _IncompleteTransfer(f"selected source returned HTTP {status}")
                if status != 200:
                    detail = describe_response_failure(response)
                    raise ValueError(f"selected source returned {detail}; expected HTTP 200")
                with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".pinned-", delete=False) as stream:
                    temporary = Path(stream.name)
                    digest, received = hashlib.sha256(), 0
                    # A proxy's Content-Length may describe the HTTP transfer encoding.
                    for chunk in response.iter_content(chunk_size=64 * 1024):
                        received += len(chunk)
                        _require(received <= expected_bytes,
                                 f"selected source exceeds expected {expected_bytes} bytes (received {received})")
                        stream.write(chunk)
                        digest.update(chunk)
                    if received < expected_bytes:
                        raise _IncompleteTransfer(
                            f"selected source ended after {received} bytes; expected {expected_bytes}")
                    actual_sha = digest.hexdigest()
                    _require(actual_sha == expected_sha,
                             f"selected source SHA-256 differs at the expected size ({received} bytes)")
                    stream.flush()
                    os.fsync(stream.fileno())
            os.replace(temporary, destination)
            return {"bytes": received, "sha256": actual_sha, "transport": "verified_https"}
        except _IncompleteTransfer as error:
            failure = str(error)
        except (http_errors.SSLError, http_errors.ProxyError) as error:
            raise ValueError(f"selected source connection refused ({describe_request_failure(error)})") from None
        except (http_errors.Timeout, http_errors.ConnectionError, http_errors.ChunkedEncodingError) as error:
            failure = f"selected source transfer interrupted ({describe_request_failure(error)})"
        except http_errors.RequestException as error:
            raise ValueError(f"selected source request failed ({describe_request_failure(error)})") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        if attempt == attempts:
            raise ValueError(f"{failure} (attempts: {attempt})")
        time.sleep(attempt)


def collect_meeting_sources(selection, destination, session, *, dry_run=False):
    """Collect only selected paths; all other meeting files remain outside this run."""
    destination = Path(destination)
    rows = []
    for pin in selection["files"]:
        target = destination.joinpath(*_relative(pin["path"]).parts)
        _require(target.resolve().is_relative_to(destination.resolve()), "selected source escapes destination")
        for parent in target.parents:
            _require(not parent.is_symlink(), "selected source path contains a symlink")
        if dry_run:
            rows.append({"path": pin["path"], "status": "planned"})
        elif verify_file(target, pin):
            rows.append({"path": pin["path"], "status": "verified_existing"})
        else:
            receipt = download_verified(session, pin["url"], target, pin)
            rows.append({"path": pin["path"], "status": "downloaded", **receipt})
    return {"scope": "selected_files", "whole_meeting_downloaded": False,
            "files": rows, "selected_files": len(rows)}
