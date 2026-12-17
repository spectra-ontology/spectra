#!/usr/bin/env python3
"""bounded_scope.py — 선택 구축과 갱신에서 같은 자료 신원 계약을 검사한다.

Spec: docs/common/process/internal_install_guide.md 범위 고르기.
Ontology: 선택한 규격·Release와 원문·생성 자료의 식별자 대조.
Cycle: 범위 준비·원문 검증·파싱·적재·범위 CQ.
배경: 원문 선택만 줄인 뒤 기존 전체 자료를 소비하는 실행을 차단한다.
사용: prepare_scope.py·run_bootstrap.py와 갱신 실행기가 import한다.
LLM 호출: 없음. 네트워크·DB·모델 접근 없음.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from bootstrap_runtime import Refused, file_manifest, relative_file

KINDS = ('TS', 'TR', 'CR', 'tdoc', 'meetings', 'email')
EMAIL_MAX_MESSAGES = 32
SELECTION_KEYS = {'data_kinds', 'specs', 'releases', 'mail'}
SPEC_RE = re.compile(r'\d{2}\.\d{3}(?:-\d+)*')
TDOC_WGS = tuple(f'RAN{number}' for number in range(1, 6))
SPEC_KINDS = ('TS', 'TR')
BUILD_MODE_REQUIRED_MESSAGE = (
    '새 범위에는 구축 모드를 명시한다. 소량 업무 구축은 --build-mode bounded --scope RAN1 '
    '--data-kind TS --spec RAN1:38.214 --release 18로 선택한다. '
    '회의·TDoc 구축은 --build-mode bounded --scope RAN1:115-116 --data-kind tdoc로 선택한다. '
    '선택 WG의 전체 구축 경로가 필요하면 --build-mode full을 명시한다. '
    'full의 회의 조건은 TS·TR·CR·메일 범위를 줄이지 않는다.'
)
MATERIAL_REQUIRED_MESSAGE = (
    '자료 종류 또는 자료별 선택이 빠졌다. TS/TR은 --document WG:종류:규격:Release로 '
    '선택하거나 --data-kind TS 또는 TR과 --spec·--release를 함께 지정한다. '
    '회의 기고문은 --data-kind tdoc와 회의 범위 또는 --meeting을 지정한다.\n'
    '예시: PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --preview --profile cpu '
    '--build-mode bounded --scope RAN1 --data-kind TS --spec RAN1:38.214 --release 18\n'
    '예시의 자료는 자신의 목적에 맞게 선택한다. 회의록·CR·메일을 포함한 자료별 입력은 '
    'docs/common/process/internal_install_guide.md의 5.2절을 따른다.'
)


def is_bounded(scope: dict | None) -> bool:
    return isinstance(scope, dict) and scope.get('build_mode') == 'bounded'


def is_tdoc_scope(scope: dict | None) -> bool:
    return (is_bounded(scope) and isinstance(scope.get('selection'), dict)
            and scope['selection'].get('data_kinds') == ['tdoc'])


def is_meeting_scope(scope: dict | None) -> bool:
    return (is_bounded(scope) and isinstance(scope.get('selection'), dict)
            and scope['selection'].get('data_kinds') in (['tdoc'], ['meetings']))


def is_spec_scope(scope: dict | None) -> bool:
    if not is_bounded(scope) or not isinstance(scope.get('selection'), dict):
        return False
    kinds = scope['selection'].get('data_kinds')
    return isinstance(kinds, list) and bool(kinds) and all(kind in SPEC_KINDS for kind in kinds)


def _validate_standalone_wgs(scope: dict, label: str) -> None:
    wgs = scope.get('wgs')
    if (not isinstance(wgs, list) or not wgs
            or any(not isinstance(wg, str) or wg not in TDOC_WGS for wg in wgs)
            or len(wgs) != len(set(wgs))
            or scope.get('requested') != {wg: None for wg in wgs} or scope.get('meeting_filters')):
        raise Refused(f'{label} 단독 구축은 RAN1~5의 WG와 해당 자료만 선택한다')


def cr_pack_identity(url: str) -> str:
    """명시한 공식 RP ZIP URL에서 팩 번호를 얻고 경로 우회를 거절한다."""
    if not isinstance(url, str):
        raise Refused('CR 팩에는 공식 HTTPS ZIP URL을 지정한다')
    try:
        parsed = urlsplit(url)
        valid = (parsed.scheme == 'https' and parsed.netloc == 'www.3gpp.org'
                 and not parsed.query and not parsed.fragment
                 and re.fullmatch(r'/ftp/tsg_ran/TSG_RAN/TSGR_+[0-9]+[A-Za-z0-9_-]*/Docs/RP-[0-9]{6,7}\.zip', parsed.path))
    except ValueError:
        valid = False
    if not valid:
        raise Refused('CR 팩은 www.3gpp.org의 TSG_RAN 회의 Docs/RP-번호.zip 공식 URL로 지정한다')
    return Path(parsed.path).stem


def _validate_cr_selection(scope: dict, selected: dict) -> None:
    _validate_standalone_wgs(scope, 'CR')
    packs = selected.get('cr_packs')
    if selected['specs'] != {} or selected['mail'] is not None or not isinstance(packs, list) or not packs:
        raise Refused('CR 단독 구축은 명시한 팩 URL·Release만 선택한다')
    identities = []
    for row in packs:
        if (not isinstance(row, dict) or set(row) != {'wg', 'release', 'url'}
                or row.get('wg') not in scope['wgs'] or type(row.get('release')) is not int):
            raise Refused('CR 팩의 WG·Release·URL 형식이 다르다')
        release_number(row['release'])
        cr_pack_identity(row['url'])
        identities.append((row['wg'], row['release'], row['url']))
    if (identities != sorted(set(identities))
            or {row['wg'] for row in packs} != set(scope['wgs'])
            or selected['releases'] != sorted({row['release'] for row in packs})):
        raise Refused('CR 팩 선택의 정렬·중복·WG·Release 요약이 다르다')


def _validate_email_selection(scope: dict, selected: dict) -> None:
    _validate_standalone_wgs(scope, '메일')
    mail = selected['mail']
    if (selected['specs'] != {} or selected['releases'] != [] or not isinstance(mail, dict)
            or set(mail) != {'messages'} or not isinstance(mail['messages'], list) or not mail['messages']):
        raise Refused('메일 단독 구축은 정확한 메시지 목록을 명시한다. 기간 전체 수집과 구분한다')
    if len(mail['messages']) > EMAIL_MAX_MESSAGES:
        raise Refused(f'정확 메일 구축은 한 실행에서 {EMAIL_MAX_MESSAGES}개까지 선택한다')
    identities = []
    for row in mail['messages']:
        if (not isinstance(row, dict) or set(row) != {'wg', 'archive_code', 'msg_id'}
                or row.get('wg') not in scope['wgs'] or not isinstance(row.get('archive_code'), str)
                or re.fullmatch(r'[0-9]{2}(?:0[1-9]|1[0-2])[A-E](?:_[0-9]+)?', row['archive_code']) is None
                or not isinstance(row.get('msg_id'), str)
                or re.fullmatch(r'[A-Za-z0-9_-]+\.' + re.escape(row['archive_code']), row['msg_id']) is None):
            raise Refused('메일은 WG:archive_code:msg_id를 지정하고 메시지 ID의 archive 코드와 대조한다')
        identities.append((row['wg'], row['archive_code'], row['msg_id']))
    if identities != sorted(set(identities)) or {row['wg'] for row in mail['messages']} != set(scope['wgs']):
        raise Refused('메일 메시지 선택의 정렬·중복·WG 요약이 다르다')


def _validate_meeting_selection(scope: dict, selected: dict) -> None:
    wgs, requested = scope.get('wgs'), scope.get('requested')
    if (not isinstance(wgs, list) or not wgs
            or any(not isinstance(wg, str) or wg not in TDOC_WGS for wg in wgs)
            or len(wgs) != len(set(wgs)) or not isinstance(requested, dict)
            or set(requested) != set(wgs)):
        raise Refused('제한 회의·TDoc 구축은 RAN1~5의 WG와 각 회의 조건을 명시한다')
    if selected['specs'] != {} or selected['releases'] != [] or selected['mail'] is not None:
        raise Refused('회의·TDoc 전용 구축에는 규격·Release·메일 조건을 함께 지정하지 않는다')
    filters = scope.get('meeting_filters', {})
    if not isinstance(filters, dict) or set(filters) - set(wgs):
        raise Refused('회의 폴더 조건은 선택한 WG 안에서 지정한다')
    for wg in wgs:
        bounds = requested[wg]
        if bounds is not None and (not isinstance(bounds, list) or len(bounds) != 2
                or any(value is not None and (type(value) is not int or value < 0) for value in bounds)
                or (all(value is not None for value in bounds) and bounds[0] > bounds[1])):
            raise Refused(f'{wg}: 회의 범위 형식이 다르다')
        group = filters.get(wg, {})
        if not isinstance(group, dict) or set(group) - {'include', 'exclude'}:
            raise Refused(f'{wg}: 회의 폴더 조건은 include·exclude 목록을 사용한다')
        for values in group.values():
            if (not isinstance(values, list)
                    or any(not isinstance(name, str) or re.fullmatch(rf'TSGR{wg[-1]}_+\d+[A-Za-z0-9_-]*', name) is None
                           for name in values)
                    or len(values) != len(set(values))):
                raise Refused(f'{wg}: 회의 폴더 이름 또는 중복 조건을 확인한다')
        if set(group.get('include', [])) & set(group.get('exclude', [])):
            raise Refused(f'{wg}: 같은 회의 폴더를 포함·제외 조건에 함께 지정했다')
        if not group.get('include') and (bounds is None or any(value is None for value in bounds)):
            raise Refused(f'{wg}: 제한 회의·TDoc 구축은 양끝 회의 번호 또는 포함할 정확한 폴더를 지정한다')


def release_number(value: str | int) -> int:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r'Rel-[1-9][0-9]*', value):
        number = int(value[4:])
    else:
        raise Refused('Release는 정수 번호 또는 Rel-번호로 지정한다')
    if not 1 <= number <= 35:
        raise Refused('Release 번호는 원문 판 코드가 표현하는 1~35에서 지정한다')
    return number


def _document_key(row: dict) -> tuple:
    return row['wg'], row['kind'], row['spec'], row['release']


def _validate_spec_selection(scope: dict, selected: dict) -> None:
    """규격마다 한 판본을 고르고 자료 종류·WG별 실제 조합을 고정한다."""
    wgs = scope.get('wgs')
    if (not isinstance(wgs, list) or not wgs
            or any(not isinstance(wg, str) or wg not in TDOC_WGS for wg in wgs)
            or len(wgs) != len(set(wgs))):
        raise Refused('제한 TS·TR 구축은 RAN1~5의 서로 다른 WG를 명시한다')
    kinds, specs, releases = (selected.get(key) for key in ('data_kinds', 'specs', 'releases'))
    if isinstance(kinds, list) and not kinds:
        raise Refused(MATERIAL_REQUIRED_MESSAGE)
    if (not isinstance(kinds, list) or not kinds
            or any(not isinstance(kind, str) or kind not in SPEC_KINDS for kind in kinds)
            or kinds != sorted(set(kinds))):
        raise Refused('제한 규격 구축은 TS·TR 자료만 선택한다. 회의 TDoc·CR·메일은 별도 경로를 사용한다')
    if (not isinstance(specs, dict) or set(specs) != set(wgs)
            or any(not isinstance(values, list) or not values
                   or any(not isinstance(number, str) or SPEC_RE.fullmatch(number) is None for number in values)
                   or values != sorted(set(values)) for values in specs.values())):
        raise Refused('제한 규격 구축은 선택 WG마다 --spec WG:규격을 지정한다. '
                      '규격 번호는 RAN1:38.214처럼 정확히 쓰고, 자료별 선택은 --document로 지정한다')
    if (not isinstance(releases, list) or not releases
            or any(type(number) is not int for number in releases)
            or releases != sorted(set(releases))):
        raise Refused('제한 규격 구축의 Release 목록이 비었거나 중복되었다. '
                      '--release 18처럼 지정하거나 --document에 자료별 Release를 명시한다')
    for number in releases:
        release_number(number)
    if selected['mail'] is not None:
        raise Refused('메일은 --mail-message로 정확 메시지를 지정한다')
    if scope.get('meeting_filters') or scope.get('requested') != {wg: None for wg in wgs}:
        raise Refused('TS·TR 규격 선택과 회의 조건은 별도 구축 경로에서 지정한다')
    documents = selected.get('documents')
    if 'documents' not in selected:
        if len(kinds) != 1 or len(releases) != 1:
            raise Refused('자료별 종류·Release가 다르면 --document WG:TS|TR:규격:Release로 정확히 묶어 지정한다')
        return
    if not isinstance(documents, list) or not documents:
        raise Refused('자료별 선택은 비어 있지 않은 documents 목록으로 기록한다')
    identities = set()
    for row in documents:
        if (not isinstance(row, dict) or set(row) != {'wg', 'kind', 'spec', 'release'}
                or not isinstance(row['wg'], str) or row['wg'] not in wgs
                or not isinstance(row['kind'], str) or row['kind'] not in kinds
                or not isinstance(row['spec'], str) or SPEC_RE.fullmatch(row['spec']) is None
                or type(row['release']) is not int):
            raise Refused('자료별 선택의 WG·종류·규격·Release 형식이 다르다')
        release_number(row['release'])
        identity = row['wg'], row['kind'], row['spec']
        if identity in identities:
            raise Refused('한 WG·자료 종류·규격에는 판본 한 개만 선택한다. 중복·복수 Release는 별도 환경에서 비교한다')
        identities.add(identity)
    if documents != sorted(documents, key=_document_key):
        raise Refused('자료별 선택은 WG·종류·규격·Release 순서로 고정한다')
    if (sorted({row['kind'] for row in documents}) != kinds
            or sorted({row['release'] for row in documents}) != releases
            or {wg: sorted({row['spec'] for row in documents if row['wg'] == wg}) for wg in wgs} != specs):
        raise Refused('자료별 선택과 WG·종류·규격·Release 요약이 다르다')


def validate_selection(scope: dict, *, check_namespace: bool = True) -> dict:
    """실제로 연결된 제한 DAG의 입력만 수락한다. full 계약은 여기서 바꾸지 않는다."""
    if not is_bounded(scope):
        raise Refused('제한 구축의 build_mode는 bounded여야 한다')
    selected = scope.get('selection')
    if (not isinstance(selected, dict)
            or set(selected) not in (SELECTION_KEYS, SELECTION_KEYS | {'documents'}, SELECTION_KEYS | {'cr_packs'})):
        raise Refused('제한 자료 선택 계약의 필드가 다르다')
    kinds = selected.get('data_kinds')
    if kinds in (['tdoc'], ['meetings']):
        if set(selected) != SELECTION_KEYS:
            raise Refused('회의·TDoc 구축에는 TS·TR 자료별 선택을 함께 기록하지 않는다')
        _validate_meeting_selection(scope, selected)
    elif kinds == ['CR']:
        if set(selected) != SELECTION_KEYS | {'cr_packs'}:
            raise Refused('CR 단독 구축은 정확한 cr_packs 목록을 명시한다')
        _validate_cr_selection(scope, selected)
    elif kinds == ['email']:
        if set(selected) != SELECTION_KEYS:
            raise Refused('메일 단독 구축에는 다른 자료 선택을 함께 기록하지 않는다')
        _validate_email_selection(scope, selected)
    else:
        if 'cr_packs' in selected:
            raise Refused('CR 팩은 다른 자료 종류와 별도 실행에서 구축한다')
        _validate_spec_selection(scope, selected)
    if scope.get('full') is not False:
        raise Refused('제한 구축을 전체 구축 상태로 기록하지 않는다')
    minimum = scope.get('company_min_tdocs', 10)
    if type(minimum) is not int or minimum < 1:
        raise Refused('Company 생성 기준은 양의 정수로 지정한다')
    if check_namespace and scope.get('namespace') != selection_digest(scope)[:16]:
        raise Refused('제한 구축 namespace와 선택 조건의 SHA가 다르다')
    return selected


def selection_digest(scope: dict) -> str:
    payload = {key: scope.get(key) for key in ('build_mode', 'wgs', 'requested', 'meeting_filters',
                                             'company_min_tdocs', 'selection')}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def selection_from_options(*, build_mode: str | None = None, data_kinds=(), specs=(),
                           releases=(), documents=(), cr_packs=(), mail_messages=(), mail_from: str | None = None,
                           mail_until: str | None = None, previous: dict | None = None,
                           wgs: list[str], requested: dict, meeting_filters: dict | None = None,
                           company_min_tdocs: int = 10) -> dict:
    """설치·미리보기에서 같은 stdlib 선택 검사를 사용한다. 파일을 읽거나 쓰지 않는다.

    반환값은 기존 scope에 합칠 build_mode/selection/namespace 필드이다.
    규격의 초기 WG 매핑 검사는 호출자가 별도로 수행한다.
    """
    changed = any((data_kinds, specs, releases, documents, cr_packs, mail_messages, mail_from, mail_until))
    mode = build_mode or (previous or {}).get('build_mode', 'full')
    if mode not in {'full', 'bounded'}:
        raise Refused('build_mode는 full 또는 bounded로 지정한다')
    if mode == 'full':
        # Legacy scopes retain their full DAG only when resuming the same contract.
        # A new WG/meeting selection must not silently opt into every other source.
        if build_mode is None and (
                previous is None or previous.get('wgs') != wgs
                or previous.get('requested') != requested
                or previous.get('meeting_filters', {}) != (meeting_filters or {})
                or previous.get('company_min_tdocs', 10) != company_min_tdocs):
            raise Refused(BUILD_MODE_REQUIRED_MESSAGE)
        if changed:
            raise Refused('--data-kind·--spec·--release·--document·메일 기간은 --build-mode bounded와 함께 사용한다')
        return {'build_mode': 'full'} if build_mode or 'build_mode' in (previous or {}) else {}
    if not changed and is_bounded(previous):
        validate_selection(previous)
        selected = previous['selection']
    elif cr_packs:
        if (specs or releases or documents or mail_messages or mail_from or mail_until
                or data_kinds and list(data_kinds) != ['CR']):
            raise Refused('--cr-pack은 CR 팩·Release만 선택하며 다른 자료 조건과 별도로 사용한다')
        rows = []
        for value in cr_packs:
            fields = value.split(':', 2) if isinstance(value, str) else []
            if len(fields) != 3 or re.fullmatch(r'(?:Rel-)?[1-9][0-9]*', fields[1]) is None:
                raise Refused('--cr-pack은 WG:Release:공식ZIP_URL로 지정한다')
            rows.append({'wg': fields[0], 'release': release_number(int(fields[1].removeprefix('Rel-'))),
                         'url': fields[2]})
        selected = {'data_kinds': ['CR'], 'specs': {}, 'releases': sorted({row['release'] for row in rows}),
                    'mail': None, 'cr_packs': sorted(rows, key=lambda row: (row['wg'], row['release'], row['url']))}
    elif mail_messages:
        if (specs or releases or documents or mail_from or mail_until
                or data_kinds and list(data_kinds) != ['email']):
            raise Refused('--mail-message는 정확한 메시지만 선택하며 다른 자료·기간 조건과 별도로 사용한다')
        rows = []
        for value in mail_messages:
            fields = value.split(':') if isinstance(value, str) else []
            if len(fields) != 3:
                raise Refused('--mail-message는 WG:archive_code:msg_id로 지정한다')
            rows.append(dict(zip(('wg', 'archive_code', 'msg_id'), fields)))
        selected = {'data_kinds': ['email'], 'specs': {}, 'releases': [],
                    'mail': {'messages': sorted(rows, key=lambda row: (row['wg'], row['archive_code'], row['msg_id']))}}
    elif documents:
        if specs or releases or mail_from or mail_until:
            raise Refused('--document는 --spec·--release·메일 기간과 섞지 않는다. 각 자료의 판본을 정확히 지정한다')
        rows = []
        for value in documents:
            if not isinstance(value, str):
                raise Refused('--document는 WG:TS|TR:규격:Release 형식의 문자열이다')
            fields = value.split(':')
            if (len(fields) != 4 or fields[0] not in wgs or fields[1] not in SPEC_KINDS
                    or SPEC_RE.fullmatch(fields[2]) is None
                    or re.fullmatch(r'(?:Rel-)?[1-9][0-9]*', fields[3]) is None):
                raise Refused(f'{value!r}: --document WG:TS|TR:규격:Release 형식과 선택 WG를 확인한다')
            number = release_number(int(fields[3].removeprefix('Rel-')))
            rows.append(dict(zip(('wg', 'kind', 'spec', 'release'), (*fields[:3], number))))
        kinds = sorted({row['kind'] for row in rows})
        if data_kinds and (len(data_kinds) != len(set(data_kinds)) or sorted(data_kinds) != kinds):
            raise Refused('--document의 자료 종류와 --data-kind 목록이 다르다')
        selected = {'data_kinds': kinds,
                    'specs': {wg: sorted({row['spec'] for row in rows if row['wg'] == wg}) for wg in wgs},
                    'releases': sorted({row['release'] for row in rows}), 'mail': None,
                    'documents': sorted(rows, key=_document_key)}
    else:
        numbers: dict[str, list[str]] = {}
        for value in specs:
            wg, separator, number = value.partition(':')
            if not separator or wg not in wgs or SPEC_RE.fullmatch(number) is None:
                raise Refused(f'{value!r}: --spec은 선택한 WG:규격 번호로 지정한다. '
                              '규격 번호는 38.214처럼 소수점 뒤까지 명시한다(예: RAN1:38.214)')
            group = numbers.setdefault(wg, [])
            if number in group:
                raise Refused('같은 규격 선택을 두 번 지정했다')
            group.append(number)
        if len(releases) != len(set(releases)):
            raise Refused('같은 Release 선택을 두 번 지정했다')
        if len(data_kinds) != len(set(data_kinds)):
            raise Refused('같은 자료 종류를 두 번 지정했다')
        selected = {'data_kinds': sorted(data_kinds),
                    'specs': {wg: sorted(values) for wg, values in numbers.items()},
                    'releases': sorted(releases),
                    'mail': {'from': mail_from, 'until': mail_until} if mail_from or mail_until else None}
    candidate = {'build_mode': 'bounded', 'selection': selected, 'wgs': wgs,
                 'requested': requested, 'company_min_tdocs': company_min_tdocs, 'full': False}
    if meeting_filters:
        candidate['meeting_filters'] = meeting_filters
    validate_selection(candidate, check_namespace=False)
    return {'build_mode': 'bounded', 'selection': selected,
            'namespace': selection_digest(candidate)[:16]}


def load_contract(root: Path) -> dict | None:
    path = root / 'logs/common/bootstrap/scope.json'
    relative_file(root, path)
    if not path.exists():
        return None
    scope = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(scope, dict):
        raise Refused('scope.json은 JSON 객체여야 한다')
    mode = scope.get('build_mode', 'full')
    if mode not in {'full', 'bounded'}:
        raise Refused('저장된 build_mode를 확인하지 못했다')
    if mode == 'full':
        if scope.get('selection') is not None or scope.get('namespace') is not None:
            raise Refused('full 범위에 제한 구축 선택 조건이 섞여 있다')
        return None
    validate_selection(scope)
    return scope


def require_allowed_spec(scope: dict, wg: str, kind: str, spec: str, release: str | int) -> None:
    expected = {'wg': wg, 'kind': kind, 'spec': spec, 'release': f'Rel-{release_number(release)}'}
    if expected not in selected_documents(scope):
        raise Refused(f'선택 구축 범위 밖의 자료이다: {wg}/{kind}/{spec}/{release}')


def selected_documents(scope: dict, wg: str | None = None, kind: str | None = None) -> list[dict]:
    """전역 목록의 교차곱 대신 실제 선택한 자료·판본 조합을 반환한다."""
    selected = validate_selection(scope)
    rows = selected.get('documents')
    if rows is None:
        rows = [{'wg': group, 'kind': material, 'spec': spec, 'release': number}
                for group, specs in selected['specs'].items()
                for material in selected['data_kinds'] if material in SPEC_KINDS
                for spec in specs for number in selected['releases']]
    return [{'wg': row['wg'], 'kind': row['kind'], 'spec': row['spec'],
             'release': f"Rel-{row['release']}"} for row in rows
            if (wg is None or row['wg'] == wg) and (kind is None or row['kind'] == kind)]


def specs_for(scope: dict, wg: str, kind: str) -> list[str]:
    return sorted({row['spec'] for row in selected_documents(scope, wg, kind)})


def work_dir(root: Path, scope: dict, wg: str) -> Path:
    validate_selection(scope)
    if wg not in scope['wgs']:
        raise Refused('제한 구축 WG가 선택 범위 밖이다')
    path = root / 'logs/common/bootstrap/bounded' / scope['namespace'] / wg
    relative_file(root, path)
    return path


def material_work_dir(root: Path, scope: dict, wg: str, kind: str) -> Path:
    """기존 TS 실행 경로를 보존하고 혼합 자료의 검증 파일은 종류별로 분리한다."""
    if kind in ('CR', 'email', 'meetings'):
        validate_selection(scope)
        if scope['selection']['data_kinds'] != [kind]:
            raise Refused('자료별 작업 위치와 선택 종류가 다르다')
        return work_dir(root, scope, wg) / kind
    if kind not in SPEC_KINDS or not selected_documents(scope, wg, kind):
        raise Refused('선택한 WG·자료 종류의 규격이 없다')
    base = work_dir(root, scope, wg)
    if kind == 'TS' and scope['selection']['data_kinds'] == ['TS'] and 'documents' not in scope['selection']:
        return base
    return base / kind


def validate_manifest(root: Path, scope: dict, path: Path) -> dict:
    """자료별 manifest 신원과 공통 파일 SHA 계약을 함께 검사한다."""
    validate_selection(scope)
    relative_file(root, path)
    document = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(document, dict) or document.get('schema') != 1
            or document.get('scope_digest') != selection_digest(scope)
            or not isinstance(document.get('files'), dict) or not document['files']):
        raise Refused('제한 구축의 검증 입력 manifest 신원이 다르다')
    standalone_kind = scope['selection']['data_kinds'][0] if not is_spec_scope(scope) else None
    if standalone_kind in ('CR', 'email', 'meetings'):
        wg = document.get('wg')
        if (wg not in scope['wgs'] or document.get('kind') != standalone_kind
                or path.parent != material_work_dir(root, scope, wg, standalone_kind)):
            raise Refused('자료 manifest의 WG·종류·저장 위치가 고정한 선택과 다르다')
    elif is_tdoc_scope(scope):
        wg = document.get('wg')
        if not isinstance(wg, str) or wg not in scope['wgs'] or path.parent != work_dir(root, scope, wg):
            raise Refused('회의 manifest의 WG와 선택 namespace의 저장 위치가 다르다')
        if 'meetings' in document and document['meetings'] != scope.get('meetings', {}).get(wg):
            raise Refused('회의 manifest의 실제 폴더 목록과 고정 범위가 다르다')
    elif not isinstance(document.get('pairs'), list) or not document['pairs']:
        raise Refused('제한 구축의 검증 입력 manifest 신원이 다르다')
    paths = []
    for name, checksum in document['files'].items():
        if (not isinstance(name, str) or Path(name).is_absolute() or '..' in Path(name).parts
                or not isinstance(checksum, str) or re.fullmatch(r'[a-f0-9]{64}', checksum) is None):
            raise Refused('manifest는 저장소 상대경로와 SHA-256을 사용한다')
        paths.append(root / name)
    if file_manifest(root, paths) != document['files']:
        raise Refused('검증 입력 manifest 이후 원문 또는 본문 파일이 바뀌었다')
    if standalone_kind:
        return document
    legacy = ('documents' not in scope['selection'] and scope['wgs'] == ['RAN1']
              and scope['selection']['data_kinds'] == ['TS'])
    wg = document.get('wg', 'RAN1' if legacy else None)
    kind = document.get('kind', 'TS' if legacy else None)
    if (wg not in scope['wgs'] or kind not in SPEC_KINDS
            or path.parent != material_work_dir(root, scope, wg, kind)):
        raise Refused('규격 manifest의 WG·자료 종류·저장 위치가 고정한 선택과 다르다')
    expected = {(row['spec'], row['release']) for row in selected_documents(scope, wg, kind)}
    seen = set()
    for row in document['pairs']:
        if not isinstance(row, dict) or (row.get('spec'), row.get('release')) in seen:
            raise Refused('manifest 규격·Release 신원이 비었거나 중복되었다')
        require_allowed_spec(scope, wg, kind, row.get('spec'), row.get('release'))
        seen.add((row['spec'], row['release']))
    if seen != expected:
        raise Refused('검증 입력 manifest의 규격·Release가 선택 조건과 다르다')
    return document
