#!/usr/bin/env python3
"""Run bounded email adoption paths with the production email processors.

Spec: docs/common/process/internal_install_guide.md (bounded adoption checks).
Cycle: explicit official messages → E0 normalization → E1 KG → E2 local vectors
→ E3 anchors → E4 health measurements → E5 retrieval measurements.
E4/E5 component measurements retain the original full-CQ result separately.
This module starts no services. Its caller must first verify the private work
copy and isolated Neo4j/Qdrant namespace, as run_smoke does for every local step.
Call one step per process: E0 has a flat common module; later phases use the
common package. Downloaded message content belongs only to the private work copy.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from source_http import source_headers  # noqa: E402

STEPS = ('email.source', 'email.normalize', 'email.kg', 'email.vectors',
         'email.anchors', 'email.health', 'email.injection')
# Transport/work budgets bound resource use, not ontology/CQ acceptance.
MAX_RESPONSE_BYTES = 262144
MAX_CHUNKS = 128
EMAIL = Path('scripts/tsg/RAN/email')
DATA = Path('data/corpus/tsg/RAN/email/RAN1')
SEMANTIC_FIELDS = ('wg', 'archive_code', 'msg_id', 'subject', 'sender_raw',
                   'date_str', 'to_raw', 'cc_raw', 'reply_to_raw',
                   'content_type', 'body_type', 'body_plain')


class Refused(RuntimeError):
    pass


def require(condition, reason):
    if not condition:
        raise Refused(reason)


def semantic_digest(record):
    """Bind parsed source content, excluding request/session/crawl metadata."""
    value = {key: record.get(key) for key in SEMANTIC_FIELDS}
    value = {key: item.replace('\r\n', '\n').replace('\r', '\n')
             if isinstance(item, str) else item for key, item in value.items()}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def official_url(value):
    require(isinstance(value, str), 'official message URL must be a string')
    url = urlsplit(value)
    require(url.scheme == 'https' and url.netloc == 'list.etsi.org'
            and url.path == '/scripts/wa.exe' and not url.fragment,
            'only explicit official LISTSERV message URLs are supported')
    return parse_qs(url.query, keep_blank_values=True)


def validate_profile(profile):
    require(isinstance(profile, dict), 'bounded email profile must be an object')
    email = profile.get('email', profile)
    require(isinstance(email, dict) and email.get('wg') == 'RAN1',
            'bounded email profile requires RAN1')
    rows = email.get('messages')
    require(isinstance(rows, list) and 1 <= len(rows) <= 3,
            'bounded email profile requires one to three explicit messages')
    seen = set()
    for row in rows:
        require(isinstance(row, dict) and row.get('wg', 'RAN1') == 'RAN1',
                'message WG differs from the selected email profile')
        archive, mid = row.get('archive_code'), row.get('msg_id')
        require(isinstance(archive, str) and re.fullmatch(r'\d{4}[A-E](?:_\d+)?', archive)
                and isinstance(mid, str) and re.fullmatch(r'[A-Za-z0-9_.-]+', mid)
                and mid not in {'.', '..'} and mid.endswith('.' + archive)
                and mid not in seen, 'invalid or duplicated email source identity')
        seen.add(mid)
        detail, body = official_url(row.get('detail_url')), official_url(row.get('body_url'))
        require(detail.get('A2') == ['3GPP_TSG_RAN_WG1;' + mid]
                and not any(key in detail for key in ('A0', 'A1', 'A3')),
                'detail URL does not select the explicit RAN1 message')
        require(body.get('A3') == ['ind' + archive]
                and body.get('L') == ['3GPP_TSG_RAN_WG1']
                and not any(key in body for key in ('A0', 'A1', 'A2')),
                'body URL does not select the explicit RAN1 archive/list')
        require(isinstance(row.get('canonical_sha256'), str)
                and re.fullmatch(r'[0-9a-f]{64}', row['canonical_sha256']),
                'the parsed official message requires a canonical SHA-256 pin')
    return rows


def plan(profile):
    validate_profile(profile)
    return [{'id': name} for name in STEPS]


def regular_file(root, relative):
    root = root.resolve()
    path = root / relative
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root),
            'missing or unsafe email artifact: ' + str(relative))
    require(all(not parent.is_symlink() for parent in path.parents if parent != root),
            'symlinked email artifact parent')
    return path


def load(root, relative, name):
    path = regular_file(root, relative)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@contextmanager
def phase0_imports(root):
    """Scope E0's flat common.py without replacing the caller's common package."""
    absent = object()
    previous = sys.modules.get('common', absent)
    previous_path = sys.path[:]
    try:
        sys.path.insert(0, str(root / EMAIL / 'common/phase-0'))
        flat = load(root, EMAIL / 'common/phase-0/common.py', 'smoke_email_phase0_common')
        sys.modules['common'] = flat
        yield
    finally:
        sys.path[:] = previous_path
        if previous is absent:
            sys.modules.pop('common', None)
        else:
            sys.modules['common'] = previous


@contextmanager
def arguments(*args):
    previous = sys.argv
    sys.argv = [previous[0], *args]
    try:
        yield
    finally:
        sys.argv = previous


def raw_records(root, rows):
    directory = root / DATA / 'source/messages'
    expected = {directory / row['archive_code'] / (row['msg_id'] + '.json') for row in rows}
    actual = set(directory.rglob('*.json')) if directory.exists() else set()
    require(actual == expected, 'private email source must contain exactly the selected messages')
    records = []
    for row in rows:
        path = regular_file(root, (directory / row['archive_code'] / (row['msg_id'] + '.json')).relative_to(root))
        require(path.stat().st_size <= MAX_RESPONSE_BYTES * 2, 'email artifact exceeds bounded work budget')
        value = json.loads(path.read_bytes())
        require(value.get('fetch_status') == 'ok'
                and semantic_digest(value) == row['canonical_sha256'],
                'parsed email source differs from its canonical content pin')
        records.append((path, value))
    return records


def normalized(root, rows):
    raw_records(root, rows)
    path = regular_file(root, DATA / 'threads.jsonl')
    require(path.stat().st_size <= MAX_RESPONSE_BYTES * 4, 'normalized email exceeds bounded work budget')
    values = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    require(len(values) == 1, 'bounded email input must form exactly one actual thread')
    messages = values[0].get('messages', [])
    require(len(messages) == len(rows)
            and {m.get('msg_id') for m in messages} == {r['msg_id'] for r in rows},
            'normalized messages differ from the explicit source selection')
    return path, values


def bounded_fetch(url, *, get=None):
    """TLS-verified, non-redirecting, streamed GET with an observed-byte limit."""
    official_url(url)
    if get is None:
        import requests
        get = requests.get
    kwargs = dict(headers=source_headers(),
                  timeout=30, stream=True, allow_redirects=False)
    system_ca = Path('/etc/ssl/certs/ca-certificates.crt')
    if not os.environ.get('REQUESTS_CA_BUNDLE') and system_ca.is_file():
        kwargs['verify'] = str(system_ca)
    with get(url, **kwargs) as response:
        require(response.status_code == 200, 'official email GET did not return HTTP 200')
        declared = response.headers.get('Content-Length')
        require(declared is None or (declared.isdecimal() and int(declared) <= MAX_RESPONSE_BYTES),
                'official email response exceeds the transport byte budget')
        payload = bytearray()
        for block in response.iter_content(chunk_size=16384):
            require(len(payload) + len(block) <= MAX_RESPONSE_BYTES,
                    'official email response exceeds the observed byte budget')
            payload.extend(block)
        require(bool(payload), 'official email response is empty')
        return bytes(payload), response.encoding


def source(root, rows):
    phase0 = root / EMAIL / 'common/phase-0'
    sys.path.insert(0, str(phase0))
    collector = load(root, EMAIL / 'common/phase-0/03_crawl_message_detail.py', 'smoke_email_collect')
    out = root / DATA / 'source/messages'
    # No unselected pre-existing messages may enter normalization.
    require(not out.exists() or not any(out.iterdir()), 'bounded email source directory must be fresh')
    observed = []
    for row in rows:
        allowed = {row['detail_url'], row['body_url']}
        fetched = {}

        def fetch(url, **_kwargs):
            require(url in allowed and url not in fetched, 'collector requested an unselected/repeated URL')
            payload, encoding = bounded_fetch(url)
            fetched[url] = {'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload)}
            return payload, encoding

        collector.fetch_with_rate_limit = fetch
        require(collector.process_message(dict(row, wg='RAN1'), out) == 'ok',
                'original email collector did not produce a complete message')
        require(set(fetched) == allowed, 'collector did not fetch exactly the selected detail and body')
        observed.append({'msg_id': row['msg_id'], 'detail': fetched[row['detail_url']],
                         'body': fetched[row['body_url']], 'canonical_sha256': row['canonical_sha256']})
    raw_records(root, rows)
    return {'coverage': 'representative', 'phase': 'E0.receive', 'messages': len(rows),
            'downloads': len(rows) * 2, 'observed': observed, 'content_pin': 'parsed canonical SHA-256'}


def normalize(root, rows):
    records = raw_records(root, rows)
    sys.path.insert(0, str(root / EMAIL / 'common/phase-0'))
    strip = load(root, EMAIL / 'common/phase-0/06_strip_quotes.py', 'smoke_email_strip')
    from atomic_io import write_json_atomic
    for path, _record in records:
        value = strip.process_message(str(path))
        require(bool(value.get('body_original')), 'original quote stripping produced an empty message')
        destination = root / DATA / 'derived/messages' / path.parent.name / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(destination, value)
    threader = load(root, EMAIL / 'common/phase-0/08_build_threads.py', 'smoke_email_threads')
    require(threader.build_threads_for_wg('RAN1'), 'original email thread generation failed')
    normalizer = load(root, EMAIL / 'common/phase-0/10_normalize_threads.py', 'smoke_email_normalize')
    with arguments('--wg', 'RAN1'):
        require(normalizer.main() == 0, 'original email normalization failed')
    path, values = normalized(root, rows)
    return {'coverage': 'representative', 'phase': 'E0.normalize', 'threads': len(values),
            'messages': len(rows), 'normalized_sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def vector_points(root, values):
    from qdrant_client import QdrantClient
    identity = load(root, EMAIL / 'common/phase-0/message_identity.py', 'smoke_email_identity')
    expected = {identity.message_key(row['thread_key'], m['msg_id'])
                for row in values for m in row['messages']}
    client = QdrantClient(host='localhost', port=6333, timeout=60)
    try:
        count = client.count('ran1_email_chunks', exact=True).count
        require(type(count) is int and 0 < count <= MAX_CHUNKS, 'email vector population exceeds bounded scope or is empty')
        points, offset = client.scroll('ran1_email_chunks', limit=MAX_CHUNKS + 1,
                                       with_payload=True, with_vectors=True)
    finally:
        client.close()
    require(offset is None and len(points) == count
            and {p.payload.get('messageId') for p in points} == expected,
            'email vector population is not exactly the selected normalized messages')
    require(all(p.payload.get('text') and p.vector for p in points), 'email vectors or source text are missing')
    return points


def cq_result(root, relative):
    """Preserve the original full gate result; component checks never replace it."""
    path = regular_file(root, relative)
    env = dict(os.environ, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    try:
        result = subprocess.run([sys.executable, '-B', str(path)], cwd=root, env=env,
                                capture_output=True, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        return {'status': 'BLOCKED', 'reason': 'original full-CQ exceeded bounded execution time', 'exit': None}
    return {'status': 'PASS' if result.returncode == 0 else 'FAIL', 'exit': result.returncode,
            'script': str(relative), 'diagnostic': (result.stdout + result.stderr)[-2400:]}


@contextmanager
def bounded_resolution_generation(producer, source_rows):
    """Add a bounded source fence while retaining the original reconciler."""
    original = producer.read_source
    digest = producer.source_digest(source_rows)

    def read(wg):
        current = original(wg)
        require(1 <= len(current) <= 3 and producer.source_digest(current) == digest,
                'Resolution source changed after bounded scope selection')
        return current

    producer.read_source = read
    try:
        yield
    finally:
        producer.read_source = original


def identifier_counts(helpers, canon_map, ambiguous, ai_keys, points):
    """Measure the producer's exact keys without deriving scores or writing edges."""
    counts = dict(chunks=len(points), chunks_with_meeting_key=0, meeting_matches=0,
                  meeting_key_no_node=0, ambiguous_canonical_dropped=0,
                  agenda_matches=0, agenda_pair_no_node=0)
    for point in points:
        payload = point.payload or {}
        keys = {helpers.norm_meet_key(token) for token in (payload.get('meetingAnchors') or [])} - {None}
        agendas = helpers.extract_subject_agendas(payload.get('subject') or '')
        counts['chunks_with_meeting_key'] += bool(keys)
        for key in keys:
            canonical = 'RAN1#' + key
            if canonical in ambiguous:
                counts['ambiguous_canonical_dropped'] += 1
            elif not canon_map.get(canonical):
                counts['meeting_key_no_node'] += 1
            else:
                counts['meeting_matches'] += 1
                for agenda in agendas:
                    counts['agenda_matches' if (key, agenda) in ai_keys else 'agenda_pair_no_node'] += 1
    return counts


def deterministic_probe(root, points):
    producer = load(root, EMAIL / 'RAN1/phase-3/neo4j/03_generate_deterministic_anchors.py',
                    'smoke_email_identifier_probe')
    from neo4j import GraphDatabase
    with GraphDatabase.driver(producer.s3.NEO4J_URI, auth=producer.s3.NEO4J_AUTH) as driver:
        canonical, ambiguous, agendas = producer.preload(driver)
    return {'scope': 'selected mail chunks against actual Meeting/AgendaItem identities',
            'original_functions': ['03_generate_deterministic_anchors.preload',
                                   '01_generate_hard_anchors.norm_meet_key',
                                   '01_generate_hard_anchors.extract_subject_agendas'],
            'counts': identifier_counts(producer.s3, canonical, ambiguous, agendas, points),
            'graph_writes': 0, 'score_derivation_executed': False}


def run_step(name, root, profile):
    """Execute one email step after the caller's work/namespace identity guard."""
    require(name in STEPS, 'unknown bounded email step')
    root = Path(root).resolve()
    require((root / '.git').exists(), 'bounded email work copy requires a repository anchor')
    rows = validate_profile(profile)
    if name == 'email.source':
        with phase0_imports(root):
            return source(root, rows)
    if name == 'email.normalize':
        with phase0_imports(root):
            return normalize(root, rows)
    path, values = normalized(root, rows)
    sys.path.insert(0, str(root / 'scripts/common'))
    base = EMAIL / 'RAN1'
    if name == 'email.kg':
        module = load(root, base / 'phase-1/neo4j/01_load_email_kg.py', 'smoke_email_kg')
        stats = module.main(['--jsonl', str(path)])
        return {'coverage': 'representative', 'phase': 'E1', 'actual_loader_stats': stats}
    if name == 'email.vectors':
        module = load(root, base / 'phase-2/qdrant/01_load_email_chunks.py', 'smoke_email_vectors')
        projected = 0
        for value in values:
            anchors = module.thread_anchor_fields(value)
            for message in value.get('messages', []):
                if message.get('body_original_len'):
                    projected += len(module.message_chunks(value['thread_key'], message, anchors))
                    require(projected <= MAX_CHUNKS,
                            'email projection exceeds bounded vector budget before embeddings or writes')
        require(projected > 0, 'email projection is empty before embeddings or writes')
        module.run(estimate=False, recreate=False, resume=True)
        points = vector_points(root, values)
        require(len(points) == projected, 'email vectors differ from the bounded production projection')
        return {'coverage': 'representative', 'phase': 'E2', 'points': len(points),
                'projected_points': projected,
                'embedding': 'registered local encoder', 'paid_api_calls': 0}
    points = vector_points(root, values)
    if name == 'email.anchors':
        resolution = load(root, base / 'phase-3/qdrant/01_load_resolution_chunks.py', 'smoke_email_resolution')
        source_rows = resolution.read_source('RAN1')
        # The production reconciler deliberately processes the whole selected KG.
        # Check that scope before tokenization, local embeddings or vector writes.
        if not 1 <= len(source_rows) <= 3:
            return {'coverage': 'component_only', 'phase': 'E3',
                    'resolution_source_population': len(source_rows), 'embeddings_called': 0,
                    'deterministic_identifier_probe': deterministic_probe(root, points),
                    'reason': 'exact Resolution generation requires one to three source decisions in this bounded profile',
                    'full_cq': cq_result(root, base / 'phase-3/validation/01_validate_hard_anchor_cq.py'),
                    'unverified': ['Resolution vector generation', 'three-channel semantic anchors',
                                   'deterministic anchors', 'full E3 CQ acceptance']}
        projected = resolution.projection(source_rows)
        require(len(projected) <= MAX_CHUNKS, 'Resolution projection exceeds bounded vector budget')
        from common import resolution_vectors
        with bounded_resolution_generation(resolution_vectors, source_rows):
            resolution_stats = resolution.run(estimate=False)
        semantic = load(root, base / 'phase-3/neo4j/01_generate_hard_anchors.py', 'smoke_email_anchors')
        semantic.run(limit=None, page_size=min(128, len(points)))
        stats_path = regular_file(root, 'logs/tsg/RAN/email/RAN1/phase-3/s3_semantic_channel_stats.json')
        stats = json.loads(stats_path.read_bytes())
        require(stats['complete'] is True and stats['chunks_scanned'] == len(points)
                and all(value == 0 for value in stats['write_discrepancy'].values()),
                'original hard-anchor generation is incomplete or has unmatched graph endpoints')
        deterministic = load(root, base / 'phase-3/neo4j/03_generate_deterministic_anchors.py', 'smoke_email_deterministic')
        deterministic.run(limit=None)
        return {'coverage': 'representative', 'phase': 'E3', 'semantic': stats,
                'resolution_vectors': resolution_stats, 'deterministic': 'original producer executed'}
    if name == 'email.health':
        contract = load(root, EMAIL / 'common/phase-4/scope_contract.py', 'smoke_email_e4_contract')
        module = contract.load_measurement(root / base / 'phase-4/neo4j/04_ccr_coverage.py')
        measured, metadata = module.measure_ccr_section()
        return {'coverage': 'component_only', 'phase': 'E4', 'measured': measured,
                'measurement_metadata': metadata,
                'full_cq': cq_result(root, base / 'phase-4/verification/cq_probe_anchor_health.py'),
                'unverified': ['scope ratification', 'release lifecycle', 'semantic theta calibration',
                               'SCI/TDS', 'full E4 CQ acceptance']}
    module = load(root, base / 'phase-5/neo4j/01_injection_manifest.py', 'smoke_email_injection')
    from neo4j import GraphDatabase
    with GraphDatabase.driver(module.NEO4J_URI, auth=module.NEO4J_AUTH) as driver:
        fanout = module._measure_easy_fanout(driver)
    direct = load(root, base / 'phase-5/qdrant/01_direct_channel_theta.py', 'smoke_email_direct')
    hits = direct.deep_search(points[0].vector, depth=len(points))
    require(bool(hits) and points[0].payload['chunkId'] in {h['payload'].get('chunkId') for h in hits},
            'original direct-channel search did not retrieve the stored source vector')
    return {'coverage': 'component_only', 'phase': 'E5', 'easy_fanout': fanout,
            'direct_search': {'query': 'stored source vector', 'hits': len(hits), 'source_chunk_retrieved': True},
            'full_cq': cq_result(root, base / 'phase-5/validation/01_validate_injection_cq.py'),
            'unverified': ['reviewed natural-language probes', 'answer-agnostic theta calibration',
                           'ratified injection manifest', 'full E5 CQ acceptance']}
