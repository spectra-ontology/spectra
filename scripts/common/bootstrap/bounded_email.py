#!/usr/bin/env python3
"""정확히 선택한 메일을 원래 E-0·E-1·E-2 처리기로 독립 구축한다.

Spec: 제한 업무 구축의 정확 메시지 선택과 빈 D의 standalone 프로필.
Ontology: EmailThread·EmailMessage·Delegate 및 원래 본문 청크의 신원.
Cycle: URL 계획 → 원문 → 정규화·SHACL → 독립 KG·VDB → 실제 저장값 CQ.
배경: 아카이브 전체 수집과 D 앵커 구축을 선택 메일 수집에서 분리한다.
사용: run_bootstrap.py의 고정 범위·상속 잠금 안에서 --action과 --wg를 지정한다.
LLM 호출: 없음. download는 공식 ETSI, embed·cq는 등록된 로컬 인코더를 사용한다.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, unquote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage_graph as sg
import bounded_scope as bs
import bounded_spec_sources as sources
from bootstrap_runtime import Refused, file_hash, file_manifest, relative_file, require_inherited_lock

ROOT = sg.PROJECT_ROOT
sys.path.insert(0, str(ROOT / 'scripts/common'))
# E-0의 flat common.py와 공용 common 패키지를 서로 다른 import 경로로 읽는다.
from common import axis
from common.source_http import source_headers
from common.service_endpoints import QDRANT_URL

PHASE0 = Path('scripts/tsg/RAN/email/common/phase-0')
WGS = tuple(f'RAN{i}' for i in range(1, 6))
ACTIONS = ('preflight', 'download', 'normalize', 'shacl', 'provision', 'load', 'chunks', 'embed', 'cq')
PROFILE = 'standalone_email_exact_messages'
MAX_MESSAGES = bs.EMAIL_MAX_MESSAGES
MAX_DETAIL_BYTES = 2 * 1024 * 1024
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_TRANSFER_BYTES = 32 * 1024 * 1024
MAX_CHUNKS = 512
E_LABELS = ('EmailThread', 'EmailMessage', 'Delegate')

require = sources.require
save_json = sources.save_json
run_cli = sources.run_cli
all_files = sources.all_files


def load_module(relative: Path, name: str):
    """공유 로더의 형제 import 격리를 쓰고 검색 경로는 호출 전으로 돌린다."""
    before = list(sys.path)
    try:
        return sources.load_module(relative, name)
    finally:
        sys.path[:] = before


def native(wg: str, phase: int, filename: str):
    relative = Path('scripts/tsg/RAN/email') / wg / f'phase-{phase}' / filename
    return load_module(relative, 'bounded_email_' + wg + '_' + str(phase) + '_' + Path(filename).stem)


def selected_messages(scope: dict, wg: str | None = None) -> list[dict]:
    selected = bs.validate_selection(scope)
    require(selected['data_kinds'] == ['email'], '이 처리기는 정확 메시지의 메일 단독 범위를 사용한다')
    rows = selected['mail']['messages']
    require(len(rows) <= MAX_MESSAGES, f'정확 메일 구축은 한 실행에서 {MAX_MESSAGES}개까지 선택한다')
    if wg is not None:
        require(wg in scope['wgs'] and wg in WGS, '메일 처리 WG가 선택 범위 밖이다')
        rows = [row for row in rows if row['wg'] == wg]
        require(rows, '선택한 WG의 정확 메시지가 없다')
    return rows


def paths(root: Path, scope: dict, wg: str) -> dict[str, Path]:
    selected_messages(scope, wg)
    base = axis.tree_path('corpus', wg=wg, track='email', root=root)
    work = bs.material_work_dir(root, scope, wg, 'email')
    result = {'source': base / 'source' / 'messages', 'derived': base / 'derived',
              'threads': base / 'threads.jsonl', 'manifest': base / 'manifest.json',
              'masking': base / 'masking_missing_report.json', 'work': work,
              'responses': work / 'responses', 'chunks': work / 'native-chunks.json'}
    for path in result.values():
        relative_file(root, path)
    return result


def owned_roots(root: Path, scope: dict, wg: str) -> list[Path]:
    selected_messages(scope, wg)
    return sources.owned_roots(root, scope, wg)


def require_empty_workspace(root: Path, scope: dict) -> None:
    selected_messages(scope)
    sources.require_empty_workspace(root, scope)
    for wg in scope['wgs']:
        audit = _normalization_audit(root, wg)
        relative = relative_file(root, audit)
        require(not audit.exists() or relative in scope.get('written', {}),
                '선택 WG의 기존 메일 정규화 검사 기록을 보존한다: ' + relative)


def _json(root: Path, path: Path):
    relative_file(root, path)
    return json.loads(path.read_text(encoding='utf-8'))


def detail_url(row: dict, list_names: dict) -> str:
    """WG 레지스트리의 공식 목록명과 검증된 정확 메시지 ID로만 A2를 만든다."""
    require(row['wg'] in WGS and row['wg'] in list_names, '공식 메일 목록 WG가 다르다')
    return 'https://list.etsi.org/scripts/wa.exe?A2=' + quote(
        list_names[row['wg']] + ';' + row['msg_id'], safe=';._-')


def validate_body_url(url: str, row: dict, list_names: dict) -> str:
    """실제 상세 페이지가 가리킨 본문이 같은 공식 목록·아카이브의 A3인지 확인한다."""
    parts = urlsplit(url)
    require(parts.scheme == 'https' and parts.netloc.lower() == 'list.etsi.org'
            and parts.path.lower() == '/scripts/wa.exe' and not parts.fragment,
            '메일 본문은 공식 ETSI HTTPS wa.exe를 사용한다')
    query = parse_qs(parts.query, keep_blank_values=True)
    require(query.get('A3') == ['ind' + row['archive_code']]
            and query.get('L') == [list_names[row['wg']]]
            and not any(key in query for key in ('A0', 'A1', 'A2')),
            '상세 페이지 본문 링크의 WG·아카이브 신원이 다르다')
    return url


def preflight(root: Path, scope: dict, wg: str) -> dict:
    common = load_module(PHASE0 / 'common.py', 'bounded_email_source_common')
    index = load_module(Path('scripts/common/common/email_message_index.py'), 'bounded_email_index')
    rows = selected_messages(scope, wg)
    require(all(index.archive_code_year_month(row['archive_code']) is not None for row in rows),
            '정확 메일 선택의 아카이브 코드는 원래 수집기의 YYMM[A-E][_N] 형식을 사용한다')
    return {'profile': PROFILE, 'scope_digest': bs.selection_digest(scope),
            'namespace': scope['namespace'], 'messages': rows,
            'detail_urls': [detail_url(row, common.WG_LIST_NAMES) for row in rows],
            'limits': {'messages_per_run': MAX_MESSAGES, 'detail_bytes': MAX_DETAIL_BYTES,
                       'body_bytes': MAX_BODY_BYTES, 'transfer_bytes_per_wg': MAX_TRANSFER_BYTES,
                       'chunks_per_wg': MAX_CHUNKS},
            'content': 'native message body; attachment links retained as source metadata',
            'full_corpus_CQ_executed': False}


def fetch_response(crawler, url: str, limit: int) -> tuple[bytes, str]:
    """응답을 상한까지 스트리밍하며 리디렉션·상한 초과를 게시 전에 거절한다."""
    require(limit > 0, '선택 메일의 남은 응답 바이트 한도가 없다')
    crawler._acquire_token()
    with crawler.requests.get(url, headers=source_headers(), timeout=(10, 30),
                              stream=True, allow_redirects=False) as response:
        actual, expected = urlsplit(response.url), urlsplit(url)
        require(response.status_code == 200 and actual.scheme == expected.scheme
                and actual.netloc == expected.netloc and actual.path == expected.path
                and parse_qs(actual.query, keep_blank_values=True) == parse_qs(expected.query, keep_blank_values=True),
                '공식 메일 URL의 직접 200 응답이 필요하다')
        declared = response.headers.get('Content-Length')
        require(declared is None or declared.isdigit() and int(declared) <= limit,
                '선택 메일 응답의 선언 크기가 자원 상한을 넘는다')
        data = bytearray()
        for block in response.iter_content(chunk_size=65536):
            data.extend(block)
            require(len(data) <= limit, '선택 메일 응답이 바이트 상한을 넘는다')
        require(data, '선택 메일의 상세·본문 응답이 비어 있다')
        return bytes(data), response.encoding or 'utf-8'


@contextmanager
def _replace(module, **values):
    previous = {key: getattr(module, key) for key in values}
    try:
        for key, value in values.items():
            setattr(module, key, value)
        yield
    finally:
        for key, value in previous.items():
            setattr(module, key, value)


def _manifest(root, scope, wg, files, **extra):
    return {'schema': 1, 'scope_digest': bs.selection_digest(scope), 'wg': wg, 'kind': 'email',
            'messages': selected_messages(scope, wg), 'files': file_manifest(root, files), **extra}


def _expected_sources(root, scope, wg):
    base = paths(root, scope, wg)['source']
    return [base / row['archive_code'] / (row['msg_id'] + '.json')
            for row in selected_messages(scope, wg)]


def download(root: Path, scope: dict, wg: str) -> dict:
    plan, p = preflight(root, scope, wg), paths(root, scope, wg)
    published = p['work'] / 'source-manifest.json'
    if published.exists():
        document = source_manifest(root, scope, wg)
        return {'messages': len(document['messages']), 'bytes': document['downloaded_bytes'], 'resumed': True}
    expected = set(_expected_sources(root, scope, wg))
    require(set(all_files(root, p['source'])) <= expected,
            '메일 원문 영역에 정확 선택 밖의 파일이 있다')
    crawler = load_module(PHASE0 / '03_crawl_message_detail.py', 'bounded_email_crawler')
    transfers, received = [], 0
    expected_responses = set()
    for row, url in zip(plan['messages'], plan['detail_urls']):
        for leaf in ('detail.html', 'body.bin'):
            expected_responses.add(p['responses'] / row['archive_code'] / row['msg_id'] / leaf)
    require(set(all_files(root, p['responses'])) <= expected_responses,
            '메일 응답 영역에 정확 선택 밖의 파일이 있다')
    for row, url in zip(plan['messages'], plan['detail_urls']):
        detail, detail_encoding = fetch_response(crawler, url, min(MAX_DETAIL_BYTES, MAX_TRANSFER_BYTES - received))
        parsed = crawler.parse_detail_page(detail, url)
        body_url, _ = crawler.select_body_url(parsed['parts'], parsed['iframe_src'])
        require(body_url, '선택 메일 상세 페이지에 원래 수집기가 읽는 본문 링크가 없다')
        validate_body_url(body_url, row, crawler.WG_LIST_NAMES)
        body, body_encoding = fetch_response(crawler, body_url,
                                              min(MAX_BODY_BYTES, MAX_TRANSFER_BYTES - received - len(detail)))
        received += len(detail) + len(body)
        require(received <= MAX_TRANSFER_BYTES, '선택 WG 메일의 총 응답 바이트 상한을 넘는다')
        responses = {url: (detail, detail_encoding), body_url: (body, body_encoding)}
        def exact_fetch(requested, *args, **kwargs):
            require(requested in responses, '원래 수집기가 검증한 상세·본문 밖의 URL을 요청했다')
            return responses[requested]
        with _replace(crawler, fetch_with_rate_limit=exact_fetch):
            status = crawler.process_message({**row, 'detail_url': url}, p['source'])
        require(status == 'ok', '선택 메일의 원래 상세·본문 수집이 완료되지 않았다')
        record = {'message': row}
        for key, raw, encoding, request in (('detail', detail, detail_encoding, url),
                                            ('body', body, body_encoding, body_url)):
            path = p['responses'] / row['archive_code'] / row['msg_id'] / ('detail.html' if key == 'detail' else 'body.bin')
            relative_file(root, path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            record[key] = {'path': relative_file(root, path), 'url': request,
                           'encoding': encoding, 'bytes': len(raw)}
        transfers.append(record)
    document = _manifest(root, scope, wg, [*expected, *expected_responses],
                         transfers=transfers, downloaded_bytes=received, plan=plan)
    save_json(root, published, document)
    source_manifest(root, scope, wg)
    return {'messages': len(transfers), 'bytes': received, 'resumed': False}


def source_manifest(root: Path, scope: dict, wg: str) -> dict:
    p = paths(root, scope, wg)
    document = bs.validate_manifest(root, scope, p['work'] / 'source-manifest.json')
    rows = selected_messages(scope, wg)
    require(document.get('messages') == rows and document.get('plan') == preflight(root, scope, wg),
            '메일 원문 manifest의 정확 메시지·URL 계획이 선택과 다르다')
    require(set(all_files(root, p['source'])) == set(_expected_sources(root, scope, wg)),
            '메일 원문에 선택 밖 파일이 있거나 선택 메시지가 없다')
    transfers = document.get('transfers')
    require(isinstance(transfers, list) and [row.get('message') for row in transfers] == rows,
            '메일 원문 응답 목록이 정확 메시지 목록과 다르다')
    crawler = load_module(PHASE0 / '03_crawl_message_detail.py', 'bounded_email_source_reader')
    response_paths, total = [], 0
    for row, transfer, path in zip(rows, transfers, _expected_sources(root, scope, wg)):
        source = _json(root, path)
        require(all(source.get(key) == value for key, value in row.items()) and source.get('fetch_status') == 'ok',
                '메일 원문의 WG·아카이브·메시지 신원 또는 수집 상태가 다르다')
        detail = root / transfer['detail']['path']
        body = root / transfer['body']['path']
        expected_base = p['responses'] / row['archive_code'] / row['msg_id']
        require(detail == expected_base / 'detail.html' and body == expected_base / 'body.bin',
                '메일 원문 응답 파일이 정확 메시지의 소유 위치와 다르다')
        response_paths.extend((detail, body))
        url = detail_url(row, crawler.WG_LIST_NAMES)
        require(source.get('detail_url') == transfer['detail']['url'] == url, '선택 메일의 상세 URL이 다르다')
        parsed = crawler.parse_detail_page(detail.read_bytes(), url)
        body_url, body_type = crawler.select_body_url(parsed['parts'], parsed['iframe_src'])
        require(body_url, '메일 원문 응답에 본문 링크가 없다')
        validate_body_url(body_url, row, crawler.WG_LIST_NAMES)
        require(source.get('body_fetch_url') == transfer['body']['url'] == body_url
                and source.get('body_type') == body_type and source.get('parts') == parsed['parts'],
                '메일 상세 원문이 가리키는 본문·MIME 정보와 저장 원문이 다르다')
        charset = transfer['body']['encoding'] or 'utf-8'
        if 'charset' in body_url.lower():
            try:
                charset = unquote(body_url.split('charset')[1].split('&')[0].lstrip('=').lstrip('%3D'))
            except (IndexError, ValueError):
                pass
        require(source.get('body_plain') == crawler.decode_body(body.read_bytes(), charset),
                '메일 원문 본문이 실제 받은 바이트의 원래 디코딩 결과와 다르다')
        for field in ('subject', 'sender_raw', 'date_str', 'to_raw', 'cc_raw', 'reply_to_raw', 'content_type'):
            value = parsed.get(field)
            if field in ('subject', 'sender_raw', 'date_str'):
                value = value or None
            require(source.get(field) == value, '메일 원문 헤더가 실제 받은 상세 페이지와 다르다')
        for key, response, limit in (('detail', detail, MAX_DETAIL_BYTES), ('body', body, MAX_BODY_BYTES)):
            size = response.stat().st_size
            require(size == transfer[key]['bytes'] and 0 < size <= limit, '메일 응답 파일의 바이트 수가 다르다')
            total += size
    require(total == document.get('downloaded_bytes') and total <= MAX_TRANSFER_BYTES,
            '메일 원문 응답의 총 바이트 수가 다르다')
    require(set(all_files(root, p['responses'])) == set(response_paths)
            and set(document['files']) == set(file_manifest(root, [*_expected_sources(root, scope, wg), *response_paths])),
            '메일 원문 manifest의 파일 집합이 실제 선택 원문·응답과 다르다')
    return document


def _context_files(root: Path) -> list[Path]:
    inventory = root / 'data/inventory/RAN'
    phase1 = axis.tree_path('ontology_instances', tsg='RAN', track='formal', phase=1, root=root)
    return [*sorted(inventory.glob('List_of_Specifications_*.xlsx')),
            *sorted(phase1.glob('*/specs.jsonld'))]


def _normalization_audit(root, wg):
    return axis.tree_path('logs', tsg='RAN', track='email', root=root) / 'audit' / ('normalization_integrity_' + wg + '.json')


def _normal_files(root, scope, wg):
    p = paths(root, scope, wg)
    return [*all_files(root, p['derived']), p['threads'], p['manifest'], p['masking'], _normalization_audit(root, wg)]


def normalize(root: Path, scope: dict, wg: str) -> dict:
    source_manifest(root, scope, wg)
    p = paths(root, scope, wg)
    published = p['work'] / 'normalized-manifest.json'
    if published.exists():
        return normalized_manifest(root, scope, wg)['counts']
    stripper = load_module(PHASE0 / '06_strip_quotes.py', 'bounded_email_stripper')
    allowed = {p['derived'] / 'messages' / row['archive_code'] / (row['msg_id'] + '.json')
               for row in selected_messages(scope, wg)}
    require(set(all_files(root, p['derived'] / 'messages')) <= allowed,
            '메일 정제 입력에 정확 선택 밖의 메시지가 있다')
    before_context = file_manifest(root, _context_files(root))
    for source in _expected_sources(root, scope, wg):
        record = stripper.process_message(str(source))
        require('error' not in record, '원래 메일 본문 정제기가 실패했다')
        save_json(root, p['derived'] / 'messages' / source.relative_to(p['source']), record)
    run_cli(root, PHASE0 / '08_build_threads.py', '--wg', wg)
    run_cli(root, PHASE0 / '10_normalize_threads.py', '--wg', wg)
    run_cli(root, PHASE0 / 'verify_normalization.py', '--wg', wg)
    require(file_manifest(root, _context_files(root)) == before_context, '정규화 중 명세 번호 어휘 입력이 바뀌었다')
    source_manifest(root, scope, wg)
    counts = _json(root, p['manifest'])['counts']
    audit = _json(root, _normalization_audit(root, wg))
    require(audit.get('wg') == wg and audit.get('all_pass') is True
            and len(audit.get('checks', [])) == 5 and all(row.get('pass') is True for row in audit['checks']),
            '원래 메일 정규화 무결성 게이트의 다섯 실제 검사 결과가 필요하다')
    files = [*_normal_files(root, scope, wg), *[root / name for name in before_context]]
    document = _manifest(root, scope, wg, files, context_files=before_context, counts=counts,
                         source_manifest_sha256=file_hash(p['work'] / 'source-manifest.json'))
    save_json(root, published, document)
    return normalized_manifest(root, scope, wg)['counts']


def normalized_manifest(root: Path, scope: dict, wg: str) -> dict:
    source_manifest(root, scope, wg)
    p = paths(root, scope, wg)
    document = bs.validate_manifest(root, scope, p['work'] / 'normalized-manifest.json')
    context = file_manifest(root, _context_files(root))
    require(document.get('messages') == selected_messages(scope, wg)
            and document.get('source_manifest_sha256') == file_hash(p['work'] / 'source-manifest.json')
            and document.get('context_files') == context
            and set(document['files']) == set(file_manifest(root, [*_normal_files(root, scope, wg), *[root / n for n in context]])),
            '정규 메일의 원문·선택·명세 어휘 또는 산출물 집합이 다르다')
    stripper = load_module(PHASE0 / '06_strip_quotes.py', 'bounded_email_stripper_reader')
    expected_derived = []
    for source in _expected_sources(root, scope, wg):
        destination = p['derived'] / 'messages' / source.relative_to(p['source'])
        expected = stripper.process_message(str(source))
        actual = _json(root, destination)
        require({k: v for k, v in actual.items() if k != 'processed_at'}
                == {k: v for k, v in expected.items() if k != 'processed_at'},
                '메일 정제 본문이 실제 원문의 원래 정제 결과와 다르다')
        expected_derived.append(destination)
    require(set(all_files(root, p['derived'] / 'messages')) == set(expected_derived),
            '메일 정제 영역에 선택 밖의 메시지가 있다')
    normalizer = load_module(PHASE0 / '10_normalize_threads.py', 'bounded_email_normalizer_reader')
    catalog, _ = normalizer.load_spec_catalog()
    require(file_manifest(root, _context_files(root)) == context, '메일 검증 중 명세 어휘 입력이 바뀌었다')
    drafts = [_json(root, path) for path in sorted((p['derived'] / 'threads').glob('*.json'))]
    identities = [(wg, m.get('archive_code'), m.get('msg_id')) for draft in drafts for m in draft['messages']]
    require(Counter(identities) == Counter((r['wg'], r['archive_code'], r['msg_id']) for r in selected_messages(scope, wg)),
            '원래 스레드 처리기의 메시지 집합이 정확 선택과 다르다')
    expected = [normalizer.build_record(draft, catalog)[0] for draft in drafts]
    records = read_threads(root, scope, wg)
    require(records == expected, '정규 메일이 원래 정규화 처리기의 전 필드·순서와 다르다')
    counts = _json(root, p['manifest'])['counts']
    require(document.get('counts') == counts and counts['threads'] == len(records)
            and counts['messages_in'] == len(identities)
            and counts['messages_out'] == sum(len(row['messages']) for row in records)
            and counts['dedup_removed'] == counts['messages_in'] - counts['messages_out']
            and counts['parse_failures'] == 0, '정규 메일의 원문·보존·중복 제거 회계가 다르다')
    loader = native(wg, 1, 'neo4j/01_load_email_kg.py')
    loader.validate_input(p['threads'], loader.message_identity.message_key, loader.participant_key,
                          require_body=True, expected_wg=wg)
    return document


def read_threads(root, scope, wg):
    return [json.loads(line) for line in paths(root, scope, wg)['threads'].read_text(encoding='utf-8').splitlines() if line.strip()]


def shacl(root: Path, scope: dict, wg: str) -> dict:
    normalized_manifest(root, scope, wg)
    run_cli(root, Path('scripts/common/bootstrap/validate_email_shacl.py'), '--wg', wg)
    normalized_manifest(root, scope, wg)
    output = axis.tree_path('logs', wg=wg, track='email', phase=0, root=root) / 'shacl-structure.json'
    result = _json(root, output)
    require(result.get('passed') is True and result.get('wg') == wg
            and result.get('deferred_shape_constraints') == 0, '메일 구조 SHACL의 실제 결과가 다르다')
    return result


def provision(root: Path, scope: dict, wg: str) -> dict:
    normalized_manifest(root, scope, wg)
    return sources.provision(root, scope, wg, phase=None, runner=run_cli, module_loader=load_module)


def expected_kg(records: list[dict], rows) -> dict:
    """native Cypher의 SET·ON CREATE·nullable 속성에서 실제 저장값을 도출한다."""
    nodes, edges = {}, []
    def add(label, key, properties):
        identity = (label, key)
        require(identity not in nodes, '메일 KG의 예상 신원이 중복된다')
        nodes[identity] = {k: v for k, v in properties.items() if v is not None}
    for record in records:
        thread = rows.to_thread(record)
        key = thread['threadKey']
        add('EmailThread', key, {k: v for k, v in thread.items() if k != 'messages'})
        for message in thread['messages']:
            mid, sender = message['id'], message['delegateId']
            add('EmailMessage', mid, {k: v for k, v in message.items() if k not in ('delegateId', 'nameSurface')})
            if ('Delegate', sender) not in nodes:
                add('Delegate', sender, {'delegateId': sender, 'nameSurface': message['nameSurface']})
            edges.extend([('IN_THREAD', ('EmailMessage', mid), ('EmailThread', key)),
                          ('SENT_BY', ('EmailMessage', mid), ('Delegate', sender))])
    return {'nodes': nodes, 'edges': Counter(edges)}


def read_kg(tx) -> dict:
    nodes, identities, edges = {}, {}, []
    keys = {'EmailThread': 'threadKey', 'EmailMessage': 'id', 'Delegate': 'delegateId'}
    for row in tx.run('MATCH (n) RETURN elementId(n) AS eid,labels(n) AS labels,properties(n) AS properties'):
        require(len(row['labels']) == 1 and row['labels'][0] in keys,
                '메일 단독 KG에 D·다른 계층·혼합 라벨 노드가 있다')
        label = row['labels'][0]
        properties = dict(row['properties'])
        identity = (label, properties.get(keys[label]))
        require(identity[1] and identity not in nodes, '메일 실제 KG의 신원이 비거나 중복된다')
        nodes[identity] = properties
        identities[row['eid']] = identity
    for row in tx.run('MATCH (s)-[r]->(t) RETURN elementId(s) AS source,elementId(t) AS target,'
                      'type(r) AS type,properties(r) AS properties'):
        require(not row['properties'], '메일 단독 구조 관계에 native 밖의 속성이 있다')
        edges.append((row['type'], identities[row['source']], identities[row['target']]))
    return {'nodes': nodes, 'edges': Counter(edges)}


def verify_kg(expected: dict, actual: dict, *, partial: bool = False) -> dict:
    require(all(key in expected['nodes'] and value == expected['nodes'][key]
                for key, value in actual['nodes'].items())
            and not actual['edges'] - expected['edges'], '메일 실제 KG의 속성·소속·발신자·관계가 native 입력과 다르다')
    if not partial:
        require(actual == expected, '메일 실제 KG의 노드·관계가 native 입력에서 누락되었다')
    return {'nodes': len(actual['nodes']), 'relationships': sum(actual['edges'].values()),
            'D_nodes': 0, 'cross_layer_relationships': 0}


def _expected_kg(root, scope, wg):
    rows = load_module(Path('scripts/tsg/RAN/email/common/phase-1/email_kg_rows.py'), 'bounded_email_rows')
    return expected_kg(read_threads(root, scope, wg), rows)


def _graph(root, wg):
    from neo4j import GraphDatabase
    from common import credentials
    return GraphDatabase.driver(axis.bolt_uri(wg), auth=credentials.neo4j_auth())


def _read_graph(driver):
    from neo4j import READ_ACCESS
    with driver.session(default_access_mode=READ_ACCESS) as session:
        return session.execute_read(read_kg)


def load(root: Path, scope: dict, wg: str) -> dict:
    normalized_manifest(root, scope, wg)
    expected = _expected_kg(root, scope, wg)
    with _graph(root, wg) as driver:
        verify_kg(expected, _read_graph(driver), partial=True)
    loader = native(wg, 1, 'neo4j/01_load_email_kg.py')
    jsonl = paths(root, scope, wg)['threads']
    summary = loader.validate_input(jsonl, loader.message_identity.message_key, loader.participant_key,
                                    require_body=True, expected_wg=wg)
    metrics = loader._load(SimpleNamespace(jsonl=jsonl, prune_absent=False, dry_run=False, standalone=True), summary)
    with _graph(root, wg) as driver:
        actual = verify_kg(expected, _read_graph(driver))
    normalized_manifest(root, scope, wg)
    return {'profile': PROFILE, **actual, 'native_metrics': metrics, 'full_corpus_CQ_executed': False}


def native_chunks(root: Path, scope: dict, wg: str) -> tuple[object, list[dict]]:
    loader = native(wg, 2, 'qdrant/01_load_email_chunks.py')
    chunks, identities, point_ids = [], set(), set()
    for thread in read_threads(root, scope, wg):
        anchors = loader.thread_anchor_fields(thread)
        for message in thread['messages']:
            if not message.get('body_original_len'):
                continue
            for chunk_id, text, payload in loader.message_chunks(thread['thread_key'], message, anchors):
                point_id = loader.generate_point_id(chunk_id)
                require(chunk_id not in identities and point_id not in point_ids
                        and payload['chunkId'] == chunk_id and payload['text'] == text,
                        '메일 native 청크의 ID·본문·point ID가 충돌하거나 다르다')
                identities.add(chunk_id)
                point_ids.add(point_id)
                chunks.append({'point_id': point_id, 'chunk_id': chunk_id, 'text': text, 'payload': payload})
                require(len(chunks) <= MAX_CHUNKS, '선택 메일 청크 수가 WG 자원 상한을 넘는다')
    require(chunks, '선택 메일의 정제 본문에 적재할 native 청크가 없다')
    return loader, chunks


def chunks(root: Path, scope: dict, wg: str) -> dict:
    normalized_manifest(root, scope, wg)
    loader, documents = native_chunks(root, scope, wg)
    p = paths(root, scope, wg)
    if (p['work'] / 'chunks-manifest.json').exists():
        chunk_documents(root, scope, wg)
    else:
        save_json(root, p['chunks'], {'wg': wg, 'collection': loader.COLLECTION, 'chunks': documents})
        save_json(root, p['work'] / 'chunks-manifest.json', _manifest(root, scope, wg, [p['chunks']],
                  normalized_manifest_sha256=file_hash(p['work'] / 'normalized-manifest.json')))
    return {'collection': loader.COLLECTION, 'chunks': len(documents),
            'native_payload': True, 'body_source': 'body_original'}


def chunk_documents(root: Path, scope: dict, wg: str) -> tuple[object, list[dict]]:
    normalized_manifest(root, scope, wg)
    p = paths(root, scope, wg)
    document = bs.validate_manifest(root, scope, p['work'] / 'chunks-manifest.json')
    require(document.get('messages') == selected_messages(scope, wg)
            and document.get('normalized_manifest_sha256') == file_hash(p['work'] / 'normalized-manifest.json')
            and document['files'] == file_manifest(root, [p['chunks']]), '메일 청크의 정규 입력·파일 집합이 다르다')
    loader, expected = native_chunks(root, scope, wg)
    require(_json(root, p['chunks']) == {'wg': wg, 'collection': loader.COLLECTION, 'chunks': expected},
            '메일 청크가 원래 WG 처리기의 본문·payload·순서·point ID와 다르다')
    return loader, expected


def _scroll(client, collection):
    offset, seen, pages = None, set(), set()
    while True:
        points, following = client.scroll(collection_name=collection, offset=offset, limit=128,
                                          with_payload=True, with_vectors=True)
        for point in points:
            require(point.id not in seen, '메일 벡터 inventory에 중복 point ID가 있다')
            seen.add(point.id)
            yield point
        if following is None:
            break
        require(str(following) not in pages, '메일 벡터 페이지가 진행하지 않는다')
        pages.add(str(following))
        offset = following


def verify_vectors(client, loader, documents, *, partial=False) -> dict:
    expected = {row['point_id']: row for row in documents}
    names = {row.name for row in client.get_collections().collections}
    prefix = loader.COLLECTION.removesuffix('email_chunks')
    for name in sorted(names):
        if name.lower().startswith(prefix) and name != loader.COLLECTION:
            require(client.count(collection_name=name, exact=True).count == 0,
                    '메일 단독 구축의 선택 WG에 다른 자료의 벡터가 있다')
    if loader.COLLECTION not in names:
        require(partial, '메일 native 컬렉션이 없다')
        return {}
    info = client.get_collection(loader.COLLECTION)
    config = info.config.params.vectors
    require(not isinstance(config, dict) and config.size == loader.EMBED_DIM
            and str(getattr(config.distance, 'value', config.distance)).lower() == 'cosine',
            '메일 벡터 차원·거리 설정이 등록된 native 인코더와 다르다')
    actual = {}
    for point in _scroll(client, loader.COLLECTION):
        require(point.id in expected, '선택 메일 밖의 벡터 point ID가 있다')
        if not partial:
            require(point.payload == expected[point.id]['payload'], '메일 실제 벡터 payload의 native 전 필드가 다르다')
        vector = point.vector
        require(isinstance(vector, list) and len(vector) == loader.EMBED_DIM
                and all(type(value) in (int, float) and math.isfinite(value) for value in vector),
                '메일 벡터 차원·유한값 검사가 실패했다')
        require(sum(value * value for value in vector) > 0, '메일 벡터의 norm이 0이다')
        actual[point.id] = vector
    if not partial:
        require(actual.keys() == expected.keys(), '메일 실제 벡터에 native 청크가 누락되었다')
    return actual


def embed(root: Path, scope: dict, wg: str) -> dict:
    loader, documents = chunk_documents(root, scope, wg)
    from qdrant_client import QdrantClient
    client = QdrantClient(url=QDRANT_URL, timeout=120)
    try:
        verify_vectors(client, loader, documents, partial=True)
        metrics = loader.run(estimate=False, recreate=False, resume=True, prune_absent=False)
        actual = verify_vectors(client, loader, documents)
    finally:
        client.close()
    chunk_documents(root, scope, wg)
    return {'profile': PROFILE, 'collection': loader.COLLECTION, 'points': len(actual), 'native_metrics': metrics}


def _cosine(left, right):
    return sum(a * b for a, b in zip(left, right)) / math.sqrt(sum(a * a for a in left) * sum(b * b for b in right))


def document_vector_samples(documents: list[dict]) -> dict[int, str]:
    """원래 청크 순서에서 메시지 신원별 문서 인코더 입력 하나를 고른다."""
    seen, samples = set(), {}
    for row in documents:
        message_id = row['payload'].get('messageId')
        require(isinstance(message_id, str) and message_id,
                '메일 문서 벡터 표본의 native 메시지 신원이 비었다')
        if message_id not in seen:
            seen.add(message_id)
            samples[row['point_id']] = row['text']
    return samples


def verify_search(client, loader, documents, vectors) -> list[dict]:
    """저장 벡터의 exact cosine과 실제 검색의 순위를 비교한다. 관련성 평가와 구분한다."""
    from common.embedding_registry import embed_query_local
    from qdrant_client.models import FieldCondition, Filter, MatchValue, SearchParams
    target = documents[0]
    query = target['text'][:600]
    vector = embed_query_local(loader.COLLECTION, query)
    require(len(vector) == loader.EMBED_DIM and all(math.isfinite(v) for v in vector)
            and sum(v * v for v in vector) > 0, '메일 실제 질의 인코더의 벡터가 유효하지 않다')
    archive = target['payload']['archiveCode']
    probes = []
    for name, selected, query_filter in (
            ('selected_collection', documents, None),
            ('exact_archive', [d for d in documents if d['payload']['archiveCode'] == archive],
             Filter(must=[FieldCondition(key='archiveCode', match=MatchValue(value=archive))])),
            ('outside_archive', [], Filter(must=[FieldCondition(key='archiveCode', match=MatchValue(value='__outside_selected_mail__'))]))):
        scores = {row['point_id']: _cosine(vector, vectors[row['point_id']]) for row in selected}
        limit = min(3, len(scores)) if scores else 1
        hits = client.query_points(collection_name=loader.COLLECTION, query=vector, query_filter=query_filter,
                                   search_params=SearchParams(exact=True), limit=limit, with_payload=True).points
        require(len(hits) == min(limit, len(scores)), '메일 exact 검색의 선택·범위 밖 결과 수가 다르다')
        previous = math.inf
        threshold = sorted(scores.values(), reverse=True)[limit - 1] if scores else math.inf
        for hit in hits:
            require(hit.id in scores and abs(hit.score - scores[hit.id]) <= 1e-5
                    and scores[hit.id] >= threshold - 1e-5 and hit.score <= previous + 1e-5
                    and hit.payload == next(row['payload'] for row in selected if row['point_id'] == hit.id),
                    '메일 exact 검색의 point ID·payload·cosine·동점 허용 순위가 다르다')
            previous = hit.score
        require(len({hit.id for hit in hits}) == len(hits), '메일 exact 검색에 중복 결과가 있다')
        probes.append({'mode': name, 'hits': len(hits), 'point_ids': [hit.id for hit in hits],
                       'query_sha256': hashlib.sha256(query.encode()).hexdigest(), 'cosine_tolerance': 1e-5})
    return probes


def cq(root: Path, scope: dict, wg: str) -> dict:
    loader, documents = chunk_documents(root, scope, wg)
    with _graph(root, wg) as driver:
        kg = verify_kg(_expected_kg(root, scope, wg), _read_graph(driver))
    from qdrant_client import QdrantClient
    client = QdrantClient(url=QDRANT_URL, timeout=120)
    try:
        vectors = verify_vectors(client, loader, documents)
        document_samples = sources.verify_document_vector_samples(
            loader.COLLECTION, document_vector_samples(documents), vectors)
        probes = verify_search(client, loader, documents, vectors)
    finally:
        client.close()
    normalized = normalized_manifest(root, scope, wg)
    return {'profile': PROFILE, 'passed': True, 'source_messages': len(selected_messages(scope, wg)),
            'normalized_counts': normalized['counts'], 'kg': kg, 'vector_chunks': len(vectors),
            'document_vector_samples': document_samples,
            'native_payload_fields_equal': True, 'exact_search_probes': probes,
            'search_validation': 'same stored vectors, registered query encoder, exact cosine ranking',
            'retrieval_relevance_evaluation': False, 'full_corpus_CQ_executed': False,
            'D_anchored_profile': False, 'attachment_files_downloaded': 0}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--action', choices=ACTIONS, required=True)
    parser.add_argument('--wg', choices=WGS, required=True)
    args = parser.parse_args(argv)
    try:
        require_inherited_lock(ROOT)
        scope = bs.load_contract(ROOT)
        require(scope is not None, '정확 메일 구축 범위가 없다')
        state = _json(ROOT, ROOT / 'logs/common/bootstrap/state.json')
        require(state.get('context', {}).get('scope') == scope
                and state.get('steps', {}).get(f'bounded.email.{args.action}@{args.wg}', {}).get('status') == 'running',
                '제한 메일 처리기는 실행기의 고정 범위·running 단계 안에서 실행한다')
        selected_messages(scope, args.wg)
        result = globals()[args.action](ROOT, scope, args.wg)
        save_json(ROOT, paths(ROOT, scope, args.wg)['work'] / 'receipts' / (args.action + '.json'),
                  {'schema': 1, 'scope_digest': bs.selection_digest(scope), 'wg': args.wg,
                   'kind': 'email', 'action': args.action, 'result': result})
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (Refused, OSError, ValueError, KeyError, TypeError) as error:
        print('제한 메일 구축 거절: ' + (str(error) if isinstance(error, Refused) else type(error).__name__), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
