#!/usr/bin/env python3
"""Build small official samples into a fresh graph and local vector collections.

Spec: docs/common/process/internal_install_guide.md (bounded smoke installation).
Cycle: pinned sources → original parsers/loaders → fresh Neo4j/Qdrant → checks.
Default is a read-only plan. --execute creates a source-only work copy and uses
only the explicit input manifest; the full bootstrap/CQ corpus is a separate scope.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import signal
import shutil
import socket
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'scripts/common'))
DEFAULT_MANIFEST = HERE / 'config' / 'smoke_manifest.json'
QDRANT_PROJECT_NAME = 'qdrant'
QDRANT_COMPOSE_FILE = Path('scripts/common/infra/qdrant/docker-compose.yml')
SAMPLE_MODULES = {
    'formal_samples': ('formal.', 'smoke_formal.py'),
    'email': ('email.', 'smoke_email.py'),
    'updates': ('updates.', 'smoke_updates.py'),
}
# Section families verified against the pinned v19.5.0 document's headings.
SMOKE_SEARCH_CQ = {
    'id': 'ts38211-physical-resource-evidence',
    'question': 'Physical resource blocks and resource element mapping',
    'expected_sections': ['38.211-4.4.3', '38.211-4.4.4'],
    'match_mode': 'prefix', 'recall_at': 5,
}
SMOKE_SEARCH_LABEL_SOURCE = (
    'https://www.etsi.org/deliver/etsi_ts/138200_138299/138211/'
    '19.05.00_60/ts_138211v190500p.pdf#page=4'
)



class Refused(RuntimeError):
    pass


class ReleaseSourceMismatch(Refused):
    pass


class SmokeCancelled(RuntimeError):
    pass


def require(ok, message):
    if not ok:
        raise Refused(message)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def save(path, value):
    from common.atomic_io import write_json_atomic

    write_json_atomic(path, value, mode=0o600)


def manifest(path):
    require(path.is_file() and not path.is_symlink(), 'smoke manifest must be a regular file')
    data = json.loads(path.read_bytes())
    require(data.get('schema') == 1 and len(data.get('inputs', [])) == 1,
            'this smoke profile requires exactly one pinned TS input')
    row = data['inputs'][0]
    require((row.get('wg'), row.get('spec'), row.get('release')) == ('RAN1', '38.211', 'Rel-19'),
            'the supported smoke input is RAN1 TS38.211 Rel-19')
    url = urlsplit(row['url'])
    require(url.scheme == 'https' and url.netloc == 'www.3gpp.org' and
            url.path == '/ftp/Specs/archive/38_series/38.211/38211-j50.zip' and
            not url.query and not url.fragment, 'unexpected official TS transport identity')
    require(row.get('sha256') == '9884e06d1991484ae295f1b9073870c6c2b1c82de32af3b2d9e0d974fcc1e0d7'
            and row.get('bytes') == 1249041 and row.get('docx_member') == '38211-j50.docx',
            'the smoke profile pins the previously verified official TS bytes')
    for key, (_prefix, filename) in SAMPLE_MODULES.items():
        if key in data:
            sample = load_module(HERE / filename, 'smoke_profile_' + key)
            sample.validate_profile(data)
    return data


def check_release_source(source, *, copy_to=None):
    """Verify the release payload, optionally copying only the verified bytes."""
    document = source / 'internal_release_manifest.json'
    require(document.is_file() and not document.is_symlink(),
            '배포 소스에 internal_release_manifest.json 일반 파일이 없습니다.')
    manifest_bytes = document.read_bytes()
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    metadata = json.loads(manifest_bytes)
    require(isinstance(metadata, dict) and all(isinstance(metadata.get(key), list)
                                               for key in ('files', 'generated_files')),
            'invalid source release manifest')
    rows = metadata['files'] + metadata['generated_files']
    require(bool(rows), 'source release manifest has no files')
    if copy_to is not None:
        copy_to.mkdir(parents=True, mode=0o700)
    source_root = source.resolve()
    verified = set()
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get('path'), str)
                and type(row.get('bytes')) is int and isinstance(row.get('sha256'), str),
                'invalid file entry in source release manifest')
        relative = PurePosixPath(row['path'])
        require(bool(relative.parts) and not relative.is_absolute() and '..' not in relative.parts and
                relative.as_posix() == row['path'] and
                relative.parts[0] not in {'data', 'vectordb', 'logs', '.git'} and
                relative not in verified, 'source release contains an invalid, duplicate or excluded path')
        original = source / relative
        released_path = (original.is_file() and not original.is_symlink() and
                         original.resolve().is_relative_to(source_root))
        payload = original.read_bytes() if released_path else None
        actual_sha256 = hashlib.sha256(payload).hexdigest() if payload is not None else None
        if payload is None or len(payload) != row['bytes'] or actual_sha256 != row['sha256']:
            if payload is None:
                detail = '파일 경로 불일치. 일반 파일이 없거나 경로가 배포 폴더 밖을 가리킵니다.'
            else:
                lf_payload = payload.replace(b'\r\n', b'\n')
                if (lf_payload != payload and len(lf_payload) == row['bytes'] and
                        hashlib.sha256(lf_payload).hexdigest() == row['sha256']):
                    detail = '줄바꿈 불일치(CRLF). WSL에서 새 폴더에 공식 배포본을 다시 받으세요.'
                elif len(payload) != row['bytes']:
                    detail = f"파일 크기 불일치. 배포본 {row['bytes']}바이트, 현재 {len(payload)}바이트."
                else:
                    detail = (f"파일 내용 SHA-256 불일치. 배포본 {row['sha256']}, "
                              f"현재 {actual_sha256}.")
            raise ReleaseSourceMismatch(f'source release SHA or path mismatch: {relative}\n{detail}')
        if copy_to is not None:
            output = copy_to / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(payload)
            shutil.copymode(original, output)
        verified.add(relative)
    if copy_to is not None:
        # Parsers need a Git root. Developer history, remotes and hooks stay behind.
        initialized = subprocess.run(
            ['git', '-c', 'init.templateDir=', 'init', '--quiet', str(copy_to)],
            capture_output=True, timeout=30,
        )
        require(initialized.returncode == 0, 'could not initialize smoke work repository')
        (copy_to / document.name).write_bytes(manifest_bytes)
    return {'files': len(verified), 'manifest_sha256': manifest_sha256}


def check_namespace():
    """Refuse before touching any existing canonical SPECTRA resource."""
    from bootstrap.bootstrap_runtime import Refused as BootstrapRefused, check_docker_access

    try:
        daemon_id = check_docker_access()
    except BootstrapRefused as exc:
        raise Refused(str(exc)) from exc
    sys.path.insert(0, str(ROOT / 'scripts/common/common'))
    import axis
    instance = axis.neo4j_instance('RAN1')
    containers = ['qdrant', instance['container']]
    volumes = [f'{QDRANT_PROJECT_NAME}_qdrant-data', instance['data_volume'], instance['logs_volume']]
    for kind, names in [('container', containers), ('volume', volumes)]:
        for name in names:
            p = subprocess.run(['docker', kind, 'inspect', name], capture_output=True, timeout=15)
            require(p.returncode != 0 and b'no such' in p.stderr.lower(),
                    'fresh Docker namespace required; existing resource: ' + name)
    for port in [6333, 6334, instance['bolt'], instance['http']]:
        with socket.socket() as sock:
            sock.settimeout(.5)
            require(sock.connect_ex(('127.0.0.1', port)) != 0,
                    'fresh namespace required; occupied port: ' + str(port))
    return {'containers': containers, 'volumes': volumes, 'daemon_id': daemon_id,
            'neo4j_uri': axis.bolt_uri('RAN1')}


def inspect_created_service(step, root, daemon_id, neo4j_password):
    """Confirm container ownership before recording IDs and attached volumes."""
    from bootstrap.bootstrap_runtime import Refused as BootstrapRefused, check_docker_access
    from common import axis

    name = axis.neo4j_instance('RAN1')['container'] if step == 'infra.neo4j' else QDRANT_PROJECT_NAME
    try:
        require(check_docker_access() == daemon_id, 'Docker daemon identity changed during smoke')
    except BootstrapRefused as error:
        raise Refused('could not confirm the smoke Docker daemon: ' + str(error)) from None

    try:
        inspected = subprocess.run(['docker', 'container', 'inspect', name], capture_output=True, timeout=15)
        require(inspected.returncode == 0, f'could not inspect smoke container {name}')
        actual, = json.loads(inspected.stdout)
        configuration = actual['Config']
        if step == 'infra.neo4j':
            # The provisioner passes a fresh credential generated for this work directory.
            # Compare it in memory and keep it out of the result and diagnostic messages.
            owned = 'NEO4J_AUTH=neo4j/' + neo4j_password in (configuration.get('Env') or [])
        else:
            compose = root.resolve() / QDRANT_COMPOSE_FILE
            labels = configuration.get('Labels') or {}
            owned = all(labels.get('com.docker.compose.' + key) == value for key, value in {
                'project': QDRANT_PROJECT_NAME, 'service': QDRANT_PROJECT_NAME,
                'project.working_dir': str(compose.parent), 'project.config_files': str(compose),
            }.items())
        require(owned, f'could not establish that smoke created container {name}')
        return {'name': name, 'container_id': actual['Id'], 'image': configuration['Image'],
                'image_id': actual['Image'],
                'volumes': [{'name': mount['Name'], 'destination': mount['Destination']}
                            for mount in actual['Mounts'] if mount['Type'] == 'volume']}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError):
        raise Refused(f'could not read Docker identity for smoke container {name}') from None


def work_identity(root):
    """Internal steps only run inside the source copy created by --execute."""
    marker = root / '.smoke-work.json'
    require(marker.is_file() and not marker.is_symlink(), 'internal step requires a smoke work identity')
    value = json.loads(marker.read_bytes())
    require(value.get('source_root') == str(root.resolve()) and
            value.get('official_sha256') == manifest(DEFAULT_MANIFEST)['inputs'][0]['sha256'],
            'internal step work/source identity mismatch')
    actual = subprocess.check_output(['docker', 'info', '--format', '{{.ID}}'], timeout=15).decode().strip()
    require(value.get('daemon_id') == actual, 'internal step Docker daemon identity mismatch')
    raw = root / 'data/corpus/tsg/RAN/formal/TS/RAN1/source/38.211/Rel-19/38211-j50.zip'
    require(raw.is_file() and not raw.is_symlink() and sha(raw) == value['official_sha256'],
            'internal step official source bytes changed')
    if 'profile_sha256' in value:
        profile = root / '.smoke-profile.json'
        require(profile.is_file() and not profile.is_symlink() and sha(profile) == value['profile_sha256'],
                'internal step sample profile changed')
    return value


def download(row, root):
    import requests
    from common.collection_sources import download_verified

    directory = root / 'data/corpus/tsg/RAN/formal/TS/RAN1/source/38.211/Rel-19'
    directory.mkdir(parents=True)
    target = directory / '38211-j50.zip'
    try:
        received = download_verified(requests, row['url'], target, row, timeout=(15, 120), attempts=3)
    except ValueError as error:
        raise Refused(f'공식 TS ZIP 다운로드 실패: {target.name}: {error}') from None
    with zipfile.ZipFile(target) as archive:
        require(archive.testzip() is None, 'official outer ZIP CRC failed')
        require(archive.namelist() == [row['docx_member']], 'official ZIP member identity changed')
        info = archive.getinfo(row['docx_member'])
        require(0 < info.file_size <= 32 << 20 and not stat.S_ISLNK(info.external_attr >> 16),
                'official DOCX archive member is invalid')
        body = directory / row['docx_member']
        with archive.open(info) as source, body.open('xb') as output:
            shutil.copyfileobj(source, output)
    with zipfile.ZipFile(body) as docx:
        require(docx.testzip() is None and 'word/document.xml' in docx.namelist(), 'DOCX integrity failed')
    return dict(url=row['url'], bytes=received['bytes'], sha256=received['sha256'],
                docx_path=body.relative_to(root).as_posix(), docx_bytes=body.stat().st_size, docx_sha256=sha(body))


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def probe_meeting_listing(data):
    """Read the initial meeting listing with the same client the smoke update uses."""
    if 'updates' not in data:
        return None
    meeting = data['formal_samples']['meeting']
    label = 'RAN1 ' + meeting  # The update smoke manifest is validated as RAN1-only.
    try:
        collector = load_module(
            ROOT / 'scripts/tsg/RAN/formal/RAN1/phase-10/data-collection/01_download_meeting.py',
            'smoke_meeting_listing_collector',
        )
    except ImportError:
        raise Refused('3GPP 회의 목록 사전 점검에 필요한 패키지를 불러오지 못했습니다. 설치 안내의 패키지 준비를 확인하세요.') from None
    try:
        # The regular collector prints listing details. Preflight reports only its
        # own outcome, even when a proxy returns an unexpected HTML page.
        with open(os.devnull, 'w', encoding='utf-8') as discarded, redirect_stdout(discarded):
            folders = collector.discover_report_folders(meeting)
    except RuntimeError as error:
        raise Refused(f'3GPP 회의 목록 사전 점검({label}): {error}') from None
    finally:
        collector.SESSION.close()
    require(bool(folders), f'3GPP 회의 목록 사전 점검({label}): 고정한 회의의 회의록 폴더를 찾지 못했습니다.')
    return label


def sample_steps(data):
    """Keep bounded collection before parsing; run remaining updates last."""
    early, normal = [], []
    seen = set()
    for key, (prefix, filename) in SAMPLE_MODULES.items():
        if key not in data:
            continue
        sample = load_module(HERE / filename, 'smoke_plan_' + key)
        for step in sample.plan(data):
            name = step.get('id')
            require(isinstance(name, str) and name.startswith(prefix) and name not in seen,
                    'sample plan has an invalid or duplicate step identity')
            seen.add(name)
            argv = step.get('argv') or ['scripts/common/bootstrap/run_smoke.py', '--_step', name]
            require(isinstance(argv, list) and argv and all(isinstance(arg, str) for arg in argv),
                    'sample plan requires a command argument list')
            item = dict(step, id=name, argv=argv, family=key)
            (early if step.get('before_formal') else normal).append(item)
    if 'formal_samples' in data:
        require('formal.integration' not in seen, 'sample plan duplicates the final integration step')
        normal.append({'id': 'formal.integration', 'family': 'formal_samples',
                       'argv': ['scripts/common/bootstrap/run_smoke.py', '--_step', 'formal.integration'],
                       'after': [step['id'] for step in early + normal], 'adapter': True,
                       'service': 'neo4j', 'gpu': False})
    return early + normal


def execution_steps(data, samples=None):
    """Share the declared execution order between preview and runtime checks."""
    steps = [
        ('p3.parse', ['scripts/tsg/RAN/formal/RAN1/phase-3/ts-parser/parse_ts_docx.py', '--wg', 'RAN1']),
        ('p3.jsonld', ['scripts/tsg/RAN/formal/RAN1/phase-3/ts-parser/generate_ts_jsonld.py', '--wg', 'RAN1']),
        ('p3.jsonld.validate', ['scripts/tsg/RAN/formal/RAN1/phase-3/ts-parser/validate_ts_jsonld.py', '--wg', 'RAN1']),
        ('reference-jsonld', ['scripts/common/bootstrap/run_smoke.py', '--_step', 'reference-jsonld']),
        ('p3.shacl', ['scripts/common/bootstrap/validate_formal_shacl.py', '--wg', 'RAN1', '--phase', '3']),
        ('infra.neo4j', ['scripts/common/infra/provision_neo4j_instance.py', '--wg', 'RAN1', '--phase', '3',
                         '--additional-phase', '1']),
        ('graph-ready', ['scripts/common/bootstrap/run_smoke.py', '--_step', 'graph-ready']),
        ('reference-identities', ['scripts/common/bootstrap/run_smoke.py', '--_step', 'reference-identities']),
        ('p3.load', ['scripts/tsg/RAN/formal/RAN1/phase-3/neo4j/01_load_ts_structure.py']),
        ('graph-contract', ['scripts/common/bootstrap/run_smoke.py', '--_step', 'graph-contract']),
        ('p7-parse', ['scripts/common/bootstrap/run_smoke.py', '--_step', 'p7-parse']),
        ('infra.qdrant', ['docker', 'compose', '--project-name', QDRANT_PROJECT_NAME,
                          '-f', QDRANT_COMPOSE_FILE.as_posix(), 'up', '-d']),
        ('p7.embed', ['scripts/tsg/RAN/formal/RAN1/phase-7/qdrant/01_load_qdrant.py']),
        ('p7.check.text', ['scripts/tsg/RAN/formal/RAN1/phase-7/validation/02_spot_check_text.py']),
        ('p7.check.kg', ['scripts/tsg/RAN/formal/RAN1/phase-7/validation/03_validate_kg_connection.py']),
        ('p7.check.relevance', ['scripts/common/bootstrap/run_smoke.py', '--_step', 'search']),
    ]
    steps.extend((step['id'], step['argv']) for step in (sample_steps(data) if samples is None else samples))
    return steps


def evidence_identity(argv):
    return argv[argv.index('--_step') + 1] if '--_step' in argv else None


def validate_step_evidence(step, value):
    """Bind a measured adapter receipt to the internal command that emitted it."""
    require(isinstance(value, dict) and type(value.get('evidence_schema')) is int and
            value.get('evidence_schema') == 1 and
            value.get('smoke_step') == step,
            'missing or invalid measured evidence identity for smoke step: ' + step)
    metadata = {'evidence_schema', 'smoke_step', 'coverage', 'phase', 'reason', 'unverified', 'pending', 'full_cq'}
    body = {key: item for key, item in value.items() if key not in metadata}
    require(body and any(item not in (None, '', [], {}) for item in body.values()),
            'empty measured evidence for smoke step: ' + step)
    if step == 'formal.integration':
        checks = value.get('checks')
        require(isinstance(checks, dict) and checks.get('nodes') and checks.get('relationships') and
                checks.get('representative_paths') and isinstance(value.get('sources'), list) and value['sources'],
                'integration evidence requires measured nodes, relationships, paths and source receipts')
    return value


def read_step_evidence(step, output):
    lines = output.splitlines()
    try:
        value = json.loads(lines[-1]) if lines else None
    except ValueError:
        value = None
    return validate_step_evidence(step, value)


def phase_coverage(data, steps, receipts=None):
    """Report the selected representative paths; CQ acceptance stays in receipts."""
    phases = {f'Phase-{number}': [] for number in range(1, 12)}
    phases.update({f'Email-E{number}': [] for number in range(6)})
    phases['Phase-1'] = ['reference-jsonld', 'infra.neo4j', 'graph-ready', 'reference-identities']
    phases['Phase-3'] = ['p3.parse', 'p3.jsonld', 'p3.jsonld.validate', 'p3.shacl', 'p3.load', 'graph-contract']
    phases['Phase-7'] = ['p7-parse', 'infra.qdrant', 'p7.embed', 'p7.check.text', 'p7.check.kg', 'p7.check.relevance']
    if 'formal_samples' in data:
        phases['Phase-1'] += ['formal.p0.inputs', 'formal.p1.jsonld', 'formal.p1.load']
        for number, suffixes in {
            2: ['parse', 'jsonld', 'load.decisions', 'load.roles', 'load.embedded'],
            4: ['parse', 'jsonld', 'load'], 5: ['parse', 'jsonld', 'load'],
            6: ['parse', 'metadata', 'vectors', 'search'],
            8: ['parse', 'vectors', 'search-cache', 'search'],
            9: ['parse', 'vectors', 'search', 'releases.parse', 'releases.load', 'releases.check'],
        }.items():
            phases[f'Phase-{number}'] = [f'formal.p{number}.{suffix}' for suffix in suffixes]
        phases['integration'] = ['formal.integration']
    if 'updates' in data:
        phases['Phase-10'] = ['updates.prepare', 'updates.p10.collect', 'updates.p10.complete', 'updates.p10.evidence']
        phases['Phase-11'] = ['updates.p11.ts.complete', 'updates.p11.ts.evidence']
    if 'email' in data:
        for number, names in enumerate([['source', 'normalize'], ['kg'], ['vectors'],
                                        ['anchors'], ['health'], ['injection']]):
            phases[f'Email-E{number}'] = ['email.' + name for name in names]
    declared = dict(steps)
    require(len(declared) == len(steps), 'declared smoke steps contain duplicate identities')
    observed = {} if receipts is None else {row['id']: row for row in receipts}
    require(receipts is None or len(observed) == len(receipts), 'smoke receipts contain duplicate step identities')
    result = {}
    for phase, required in phases.items():
        require(all(name in declared for name in required), 'declared smoke phase is missing a required step: ' + phase)
        names = [name for name in declared if name in required]
        evidence_steps = [name for name in names if evidence_identity(declared[name])]
        scope = 'component_only' if phase in {'Email-E4', 'Email-E5'} else 'representative'
        states = []
        for name in names:
            row = observed.get(name)
            state = ('PENDING' if row is None else
                     'PASS' if row.get('exit') == 0 and not row.get('evidence_error') else 'FAIL')
            if state == 'PASS' and name in evidence_steps:
                try:
                    validate_step_evidence(evidence_identity(declared[name]), row.get('evidence'))
                except Refused:
                    state = 'FAIL'
                if isinstance(row.get('evidence'), dict) and row['evidence'].get('coverage') == 'component_only':
                    scope = 'component_only'
            states.append(state)
        status = ('NOT_SELECTED' if not names else 'PLANNED' if receipts is None else
                  'FAIL' if 'FAIL' in states else 'PENDING' if 'PENDING' in states else 'PASS')
        result[phase] = {'selected': bool(names), 'scope': scope if names else 'not_selected',
                         'status': status, 'steps': names, 'evidence_steps': evidence_steps}
    return result


def require_complete_coverage(data, steps, receipts):
    coverage = phase_coverage(data, steps, receipts)
    require([row.get('id') for row in receipts] == [name for name, _ in steps],
            'smoke execution is missing or reordered declared steps')
    require(all(row.get('exit') == 0 for row in receipts), 'declared smoke step failed')
    for row, (_, argv) in zip(receipts, steps):
        if evidence_identity(argv):
            validate_step_evidence(evidence_identity(argv), row.get('evidence'))
    require(all(row['status'] == 'PASS' for row in coverage.values() if row['selected']),
            'declared smoke phase coverage is incomplete')
    return coverage


def prepare_feature_scope(root, data, manifest_sha256):
    """Project existing membership fields onto the successfully loaded inputs."""
    import yaml
    selected_wgs = sorted({row['wg'] for row in data['inputs']})
    selected_specs = sorted({row['spec'] for row in data['inputs']})
    targets = ['docs/capability/feature-planning/steps/layer_axis_map.yaml',
               'docs/tsg/build/standards/spec_chapter_map.yaml']
    receipt = {'selected_wgs': selected_wgs, 'selected_specs': selected_specs,
               'manifest_sha256': manifest_sha256, 'files': []}
    for relative in targets:
        path = root / relative
        before = sha(path)
        value = yaml.safe_load(path.read_text())
        if relative == targets[0]:
            existing = value['wi_matching']['out_of_scope_instances']
            value['wi_matching']['out_of_scope_instances'] = sorted(set(existing) | ({'RAN1', 'RAN2', 'RAN3', 'RAN4', 'RAN5'} - set(selected_wgs)))
        else:
            entries = value['spec_chapter_map']
            require(set(selected_specs) <= set(entries), 'selected TS is absent from authored spec registry')
            for number, entry in entries.items():
                entry['in_corpus'] = number in selected_specs
        path.write_text(yaml.safe_dump(value, sort_keys=False, allow_unicode=True), encoding='utf-8')
        receipt['files'].append({'path': relative, 'before_sha256': before, 'after_sha256': sha(path)})
    save(root / '.smoke-feature-scope.json', receipt)
    return receipt


def wait_graph_ready(auth, uri, timeout_s=180):
    """Measure the runner's actual Bolt path before the first graph write."""
    from neo4j import GraphDatabase, Query
    from neo4j.exceptions import ServiceUnavailable, SessionExpired
    deadline = time.monotonic() + timeout_s
    attempts = 0
    def expired(_number, _frame):
        raise Refused('external Neo4j readiness exceeded its finite deadline')
    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, timeout_s)
    try:
        while True:
            attempts += 1
            try:
                with GraphDatabase.driver(uri, auth=auth, connection_timeout=3,
                                          connection_acquisition_timeout=5) as driver:
                    driver.verify_connectivity()
                    with driver.session() as session:
                        row = session.run(Query('RETURN 1 AS ready', timeout=3)).single()
                        require(row is not None and type(row['ready']) is int and row['ready'] == 1,
                                'external Neo4j readiness returned an unexpected value')
                return {'external_Bolt_read': 1, 'attempts': attempts, 'timeout_seconds': timeout_s}
            except (ServiceUnavailable, SessionExpired):
                remaining = deadline - time.monotonic()
                require(remaining > 0, 'external Neo4j readiness exceeded its finite deadline')
                time.sleep(min(1, remaining))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def check_search_relevance(evaluate_cq, hits):
    """Run the original recall gate against the fixed one-TS section labels."""
    require(bool(hits) and all(hit.get('evidence_kind') == 'body' for hit in hits),
            'search relevance requires body evidence; reference-only or empty results are insufficient')
    evaluation = evaluate_cq(SMOKE_SEARCH_CQ, hits)
    require(evaluation.get('status') == 'PASS' and evaluation.get('recall', 0) >= .5,
            'one-TS search relevance failed: ' + json.dumps(evaluation, ensure_ascii=False))
    return {'cq': dict(SMOKE_SEARCH_CQ), 'label_source': SMOKE_SEARCH_LABEL_SOURCE,
            'evaluation': evaluation, 'minimum_recall': .5,
            'scope': 'one fixed TS query; broader retrieval quality uses the WG CQ dataset'}


def check_loaded_hub(session):
    """Require the actual Phase-1 identities and Phase-3 links after loading."""
    record = session.run("""
        MATCH (variant:Spec {specNumber:$number, specRelease:$release})
        OPTIONAL MATCH (variant)-[:IN_RELEASE_OF]->(hub:Spec)
        OPTIONAL MATCH (variant)-[:SPEC_IN_RELEASE]->(rel:Release)
        RETURN count(DISTINCT variant) AS variants,
               count(DISTINCT hub) AS hubs,
               count(DISTINCT rel) AS releases,
               count(DISTINCT CASE WHEN hub.id=$hub AND hub.specNumber=$number
                    AND hub.specRelease IS NULL THEN hub END) AS valid_hubs,
               count(DISTINCT CASE WHEN rel.id=$rel AND rel.releaseName=$release
                    THEN rel END) AS valid_releases
    """, number='38.211', release='Rel-19', hub='tdoc:spec/38_211',
        rel='tdoc:release/Rel_19').single()
    counts = {name: record[name] if record else 0
              for name in ('variants', 'hubs', 'releases', 'valid_hubs', 'valid_releases')}
    require(all(value == 1 for value in counts.values()),
            'actual Phase-1 references / Phase-3 hub-release links differ: ' + str(counts))
    return {'actual_graph_hub_contract': counts, 'manual_cypher_patch': False}


def generate_reference_jsonld(root):
    """Exercise Phase-1 generators on the downloaded TS cover's identities.

    This bounded adapter supplies Spec/Release columns, not a fabricated meeting
    or TDoc list. The ordinary Phase-1 normalization, title map, publication and
    JSON-LD contracts produce the artifacts consumed by the production loader.
    """
    import pandas as pd
    parsed = json.loads((root / 'ontology/output/tsg/RAN/formal/parsed_ts/RAN1/ts_38.211_Rel-19.json').read_bytes())
    require(parsed['spec_number'] == '38.211' and parsed['release'] == 'Rel-19' and parsed['specVersion'] == '19.5.0',
            'actual TS cover identity differs from manifest')
    # The source-only package has no parsed title cache. Reuse the production
    # cover reader on the just-downloaded document before Phase-1 needs titles.
    source = root / 'data/corpus/tsg/RAN/formal/TS/RAN1/source/38.211/Rel-19/38211-j50.docx'
    preparer = load_module(root / 'scripts/common/bootstrap/prepare_inputs.py', 'smoke_title_preparer')
    cover = preparer.cover_metadata(source, 'TS', '38.211')
    require(cover is not None and cover['version'] == parsed['specVersion'] and
            cover['release'] == parsed['release'] and cover['title'].strip(),
            'downloaded TS cover has no verified title or differs from parsed identity')
    title_input = root / 'ontology/input/spec_titles.json'
    title_input.parent.mkdir(parents=True, exist_ok=True)
    save(title_input, {'_metadata': {'source': source.relative_to(root).as_posix(),
                                    'sha256': sha(source)},
                       'specs': {'38.211': cover['title']}})
    generator = load_module(root / 'scripts/tsg/RAN/formal/RAN1/phase-1/jsonld/02_reference_classes.py',
                            'smoke_reference_generator')
    frames = [pd.DataFrame([{'Spec': parsed['spec_number'], 'Release': parsed['release']}])]
    specs = generator.generate_specs(frames)
    releases = generator.generate_releases(frames)
    require(len(specs) == len(releases) == 1, 'Phase-1 reference generator identity count differs')
    directory = root / 'ontology/output/tsg/RAN/formal/instances/phase-1/RAN1'
    directory.mkdir(parents=True, exist_ok=True)
    for name, cls, values in [('specs', 'Spec', specs), ('releases', 'Release', releases)]:
        generator.save_jsonld(values, directory / (name + '.jsonld'), cls)
    return {'generator': 'phase-1/02_reference_classes.py:generate_specs/generate_releases',
            'input_adapter': 'Spec/Release columns from actual parsed TS cover; no meeting-list parsing',
            'title_source': {'document': source.relative_to(root).as_posix(), 'sha256': sha(source),
                             'reader': 'prepare_inputs.py:cover_metadata'},
            'artifacts': ['specs.jsonld', 'releases.jsonld']}


def local_step(name, root):
    """Invoke original reusable functions on this profile's explicit input only."""
    work_identity(root)
    for key, (prefix, filename) in SAMPLE_MODULES.items():
        if name.startswith(prefix):
            profile_path = root / '.smoke-profile.json'
            require(profile_path.is_file(), 'sample step requires the saved smoke profile')
            profile = manifest(profile_path)
            require(key in profile, 'sample family is not selected in this smoke profile')
            sample = load_module(root / 'scripts/common/bootstrap' / filename, 'smoke_sample_' + key)
            return sample.run_step(name, root, profile)
    if name == 'p7-parse':
        module = load_module(root / 'scripts/tsg/RAN/formal/RAN1/phase-7/ts-parser/01_parse_ts_sections.py', 'smoke_p7')
        parts = [root / 'data/corpus/tsg/RAN/formal/TS/RAN1/source/38.211/Rel-19/38211-j50.docx']
        sections, info = module.parse_ts_document('38.211', parts)
        chunks, stats = module.generate_chunks(sections, '38.211')
        require(bool(chunks), 'original P7 parser produced no chunks')
        module.save_chunks(chunks, stats, '38.211', 'Rel-19', parts)
        return {'original_parser': True, 'chunks': len(chunks), 'stats': stats}
    if name == 'reference-jsonld':
        return generate_reference_jsonld(root)
    sys.path.insert(0, str(root / 'scripts/common'))
    from common.credentials import neo4j_auth
    from neo4j import GraphDatabase
    if name == 'graph-ready':
        import axis
        return wait_graph_ready(neo4j_auth(), axis.bolt_uri('RAN1', host='127.0.0.1'))
    if name == 'graph-contract':
        import axis
        with GraphDatabase.driver(axis.bolt_uri('RAN1', host='127.0.0.1'), auth=neo4j_auth()) as driver:
            with driver.session() as session:
                return check_loaded_hub(session)
    if name == 'reference-identities':
        import axis
        loader = load_module(root / 'scripts/tsg/RAN/formal/RAN1/phase-1/neo4j/01_load_kg.py',
                             'smoke_reference_loader')
        with GraphDatabase.driver(axis.bolt_uri('RAN1', host='127.0.0.1'), auth=neo4j_auth()) as driver:
            loader.load_spec_release_references(driver, import_base=axis.import_url('RAN1', 1))
        return {'source': 'actual Phase-1 specs.jsonld/releases.jsonld',
                'loader': 'phase-1/01_load_kg.py:load_spec_release_references',
                'manual_cypher_patch': False}
    if name == 'search':
        import axis
        module = load_module(root / 'scripts/tsg/RAN/formal/RAN1/phase-7/validation/01_validate_search.py', 'smoke_search')
        client = module.SearchClient(module.Config())
        try:
            hits = client.search(SMOKE_SEARCH_CQ['question'], top_k=5, spec_filter='38.211')
        finally:
            client.qdrant.close()
        require(bool(hits) and all(h['specNumber'] == '38.211' and h['text_preview'].strip() for h in hits),
                'actual local vector search returned invalid or empty evidence')
        relevance = check_search_relevance(module.evaluate_cq, hits)
        linked = []
        with GraphDatabase.driver(axis.bolt_uri('RAN1', host='127.0.0.1'), auth=neo4j_auth()) as driver:
            with driver.session() as session:
                for hit in hits:
                    prefix = '38.211-'
                    require(hit['sectionId'].startswith(prefix), 'search Section identity invalid')
                    sid = '38.211-Rel-19-' + hit['sectionId'][len(prefix):]
                    count = session.run('MATCH (s:Section {sectionId:$id}) RETURN count(s) AS n', id=sid).single()['n']
                    require(count == 1, 'actual vector result has no unique KG Section: ' + sid)
                    linked.append(sid)
        return {'query': SMOKE_SEARCH_CQ['question'], 'original_SearchClient': True,
                'search_relevance': relevance,
                'top_k': 5, 'hits': hits, 'actual_KG_section_ids': linked,
                'scope': 'one-TS smoke; original multi-spec CQ dataset is not claimed executed'}
    raise Refused('unknown internal smoke step')


def execute(args, data):
    from bootstrap.process_stream import stop_process_group
    from common.source_http import SOURCE_USER_AGENT_ENV, source_user_agent

    namespace = check_namespace()
    require(not args.work_dir.exists() and not args.work_dir.is_symlink(), 'smoke work directory must be new')
    sys.path.insert(0, str(HERE))
    from python_profiles import select_profile
    from resource_preflight import preflight, runtime_monitor
    profile = select_profile()
    setup = preflight(repo=ROOT, venv=Path(sys.prefix),
                      state_path=ROOT / f'logs/common/bootstrap/resource-budget-{profile}-smoke.json',
                      run_key=f'smoke-{profile}', observed_paths=(args.work_dir,))
    os.environ.update(setup['environment'])
    monitor = runtime_monitor(ROOT, Path(sys.prefix), os.environ, extra_paths=(args.work_dir,))
    monitor()
    source_agent = source_user_agent()
    listing = probe_meeting_listing(data)
    if listing:
        print(f'3GPP 회의 목록 사전 점검 통과: {listing}', flush=True)
    import doctor
    rep = doctor.Report(); doctor.check_model(rep)
    if rep.count('FAIL'):
        doctor.fetch_model(); rep = doctor.Report(); doctor.check_model(rep)
    require(rep.count('FAIL') == 0, 'pinned BGE-M3 local model verification failed')
    import torch
    from common.credentials import generate_neo4j_password
    from common.gpu_duty import default_rest_ratio
    cuda_available = torch.cuda.is_available()
    require(cuda_available or args.allow_cpu, 'CUDA unavailable; explicit --allow-cpu permits this bounded profile')
    args.work_dir.mkdir(parents=True, mode=0o700)
    root = args.work_dir / 'source'
    result = {'schema': 1, 'profile': data['id'], 'started_at': utc(), 'status': 'running',
              'scope': data['scope'], 'namespace': namespace, 'CUDA': cuda_available,
              'python_executable': sys.executable,
              'full_bootstrap_executed': False, 'original_CQ_definitions_changed': False,
              'steps': [], 'created_services': []}
    output = args.work_dir / 'result.json'
    env = os.environ.copy(); env['PYTHONDONTWRITEBYTECODE'] = '1'; env['PYTHONUNBUFFERED'] = '1'
    # Inherit only the validated client ID from the release .env, not the file itself.
    env[SOURCE_USER_AGENT_ENV] = source_agent
    env['SPECTRA_GPU_REST'] = str(default_rest_ratio(cuda_available))
    env['NEO4J_PASSWORD'] = generate_neo4j_password()
    env['NEO4J_USER'] = 'neo4j'
    # Every smoke child and later source-based lookup must use the checked RAN1 instance.
    env['NEO4J_URI'] = namespace['neo4j_uri']
    env.pop('NEO4J_BOLT', None)
    env.pop('NEO4J_PORT_BASE', None)
    try:
        result['source'] = check_release_source(ROOT, copy_to=root)
        (root / '.env').write_text('NEO4J_USER=neo4j\nNEO4J_PASSWORD=' + env['NEO4J_PASSWORD'] +
                                  '\nNEO4J_URI=' + env['NEO4J_URI'] + '\n')
        (root / '.env').chmod(0o600)
        result['official_source'] = download(data['inputs'][0], root)
        save(root / '.smoke-profile.json', data)
        save(root / '.smoke-work.json', {'source_root': str(root.resolve()),
                                      'daemon_id': namespace['daemon_id'],
                                      'official_sha256': result['official_source']['sha256'],
                                      'profile_sha256': sha(root / '.smoke-profile.json')})
        save(output, result)
        planned = sample_steps(data)
        steps = execution_steps(data, planned)
        result['phase_coverage'] = phase_coverage(data, steps, [])
        result['coverage'] = {'TS': {'mode': 'runtime', 'inputs': 1},
                              **{key: {'steps': [s['id'] for s in planned if s['family'] == key]}
                                 for key in SAMPLE_MODULES if key in data}}
        for name, argv in steps:
            print('smoke:', name, flush=True)
            log = args.work_dir / (name + '.log'); started = time.monotonic()
            command = argv if argv[0] == 'docker' else [sys.executable, '-B', *argv]
            service_error = None
            with log.open('xb') as stream:
                os.chmod(log, 0o600)
                process = subprocess.Popen(command, cwd=root, env=env, stdout=stream,
                                           stderr=subprocess.STDOUT, start_new_session=True)
                try:
                    deadline = time.monotonic() + 1800
                    while True:
                        monitor()
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(command, 1800)
                        try:
                            process.wait(timeout=min(1, remaining))
                            monitor()
                            break
                        except subprocess.TimeoutExpired:
                            continue
                except BaseException:
                    stop_process_group(process, grace_seconds=10)
                    raise
                finally:
                    if name in ('infra.neo4j', 'infra.qdrant'):
                        # A provisioner may create a container before reporting failure.
                        # Save cleanup evidence before checking its exit status or readiness.
                        try:
                            result['created_services'].append(inspect_created_service(
                                name, root, namespace['daemon_id'], env['NEO4J_PASSWORD']))
                        except Refused as error:
                            service_error = str(error)
                            result.setdefault('service_evidence_errors', {})[name] = service_error
                        save(output, result)
            result['steps'].append({'id': name, 'exit': process.returncode, 'seconds': time.monotonic()-started,
                                    'log': log.name, 'log_sha256': sha(log)})
            if service_error:
                result['steps'][-1]['evidence_error'] = service_error
            # Internal adapters emit a versioned final receipt. Original CLI
            # output keeps its own format and is checked by subsequent readbacks.
            step_identity = evidence_identity(argv)
            if step_identity and process.returncode == 0:
                try:
                    result['steps'][-1]['evidence'] = read_step_evidence(
                        step_identity, log.read_text(errors='replace'))
                except Refused as error:
                    result['steps'][-1]['evidence_error'] = str(error)
            result['phase_coverage'] = phase_coverage(data, steps, result['steps'])
            save(output, result)
            require(process.returncode == 0, 'original smoke step failed: ' + name + '; see ' + str(log))
            require('evidence_error' not in result['steps'][-1],
                    result['steps'][-1].get('evidence_error', '') + '; see ' + str(log))
            if name == 'infra.qdrant':
                import requests
                deadline = time.monotonic() + 60
                while True:
                    try:
                        response = requests.get('http://127.0.0.1:6333/readyz', timeout=2)
                        if response.status_code == 200:
                            break
                    except requests.RequestException:
                        pass
                    require(time.monotonic() < deadline, 'fresh Qdrant did not become ready')
                    time.sleep(.5)
        result['phase_coverage'] = require_complete_coverage(data, steps, result['steps'])
        result['feature_scope'] = prepare_feature_scope(root, data, sha(args.manifest))
        result.update(status='PASS', finished_at=utc(), source_only_work_root=str(root),
                      next_action={
                          'target': os.environ.get('SPECTRA_INSTALL_TARGET') or None,
                          'ko': '첫 질문을 source_only_work_root의 자료로 확인하세요. 더 필요하면 규격 한 판본이나 '
                                '회의 한 건부터 별도 업무용 DB에 선택 구축하세요(--build-mode bounded).',
                          'en': 'Try your first question in source_only_work_root. If you need more data, '
                                'start a separate work DB with one spec release or one meeting (--build-mode bounded).',
                          'guide': 'docs/common/process/internal_agent_workflow.md#after-smoke',
                          'guide_en': 'docs/en/common/process/internal_agent_workflow.md#after-smoke'},
                      original_gates=['p3.jsonld.validate', 'p7.check.text', 'p7.check.kg'],
                      bounded_gates=['p3.shacl', 'graph-contract', 'p7.check.relevance'],
                      pending_scope=['original multi-spec/full-meeting CQ acceptance',
                                     'approved-agent report/answer generation',
                                     'component-only checks require their declared full-scope prerequisites'])
    except BaseException as error:
        result.update(status='FAIL', finished_at=utc(), error_type=type(error).__name__)
        raise
    finally:
        save(output, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--execute', action='store_true')
    mode.add_argument('--check-source', action='store_true',
                      help='배포 manifest와 현재 소스 파일을 읽기 전용으로 대조한다')
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument('--work-dir', type=Path)
    parser.add_argument('--allow-cpu', action='store_true')
    mode.add_argument('--_step', help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.check_source or args.execute:
            try:
                receipt = check_release_source(ROOT)
            except (Refused, OSError, ValueError) as error:
                raise ReleaseSourceMismatch(str(error)) from error
            if args.check_source:
                print(json.dumps({'source_root': str(ROOT), **receipt}, ensure_ascii=False))
                return 0
        if args._step:
            evidence = local_step(args._step, ROOT)
            require(isinstance(evidence, dict) and evidence, 'internal smoke step produced empty measured evidence')
            evidence.update(evidence_schema=1, smoke_step=args._step)
            print(json.dumps(validate_step_evidence(args._step, evidence), ensure_ascii=False)); return 0
        data = manifest(args.manifest)
        if not args.execute:
            planned = sample_steps(data)
            print(json.dumps({'profile': data, 'execute': False, 'writes': 0, 'network': 0,
                              'sample_steps': planned,
                              'phase_coverage': phase_coverage(data, execution_steps(data, planned)),
                              'default_scope': 'bounded official samples; full-scope CQ acceptance is separate'}, indent=2, ensure_ascii=False)); return 0
        args.work_dir = (args.work_dir or ROOT/'logs/common/bootstrap'/('smoke-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))).resolve()
        require(not args.work_dir.is_relative_to(ROOT/'data') and not args.work_dir.is_relative_to(ROOT/'ontology'),
                'smoke work directory must not overlap original corpus or ontology')
        def cancelled(number, _frame):
            raise SmokeCancelled('smoke interrupted by signal ' + str(number))
        signal.signal(signal.SIGTERM, cancelled); signal.signal(signal.SIGHUP, cancelled)
        result = execute(args, data)
        followup = result['next_action']
        print(f"Smoke PASS · {args.work_dir / 'result.json'}\n{followup['ko']}\n{followup['en']}",
              file=sys.stderr, flush=True)
        print(json.dumps(result, ensure_ascii=False)); return 0
    except (Refused, SmokeCancelled, OSError, ValueError, zipfile.BadZipFile, subprocess.TimeoutExpired) as error:
        print('smoke refused: ' + str(error), file=sys.stderr)
        if isinstance(error, ReleaseSourceMismatch):
            print(f'확인한 저장소: {ROOT}\n'
                  '기존 작업을 보존하고, 승인된 사내 Git 저장소나 전달받은 압축본에서 '
                  '배포본을 새 폴더에 받은 뒤 그 위치에서 같은 명령을 다시 실행하세요. 설치 안내 3.3절을 참고하세요.',
                  file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
