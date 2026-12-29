#!/usr/bin/env python3
"""패키지 설치 전에 선택 범위와 현재 자원을 읽기 전용으로 확인한다.

Spec: docs/common/process/internal_install_guide.md.
Ontology: 범위 준비기와 같은 WG·회의·규격 선택 계약을 사용한다.
Cycle: 설치 전 범위 확인 → 환경 준비 → 실제 단계 계획 확인.
배경: --plan의 환경 준비와 구분해 Python 표준 라이브러리만으로 조회한다.
사용: install.sh --preview. LLM·네트워크·DB 접근·파일 쓰기: 없음.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bounded_scope
from bootstrap_runtime import Refused, relative_file
import prepare_scope
from python_profiles import CPU_TORCH, select_profile
from resource_budget import DiskBudget, ResourceBudgetError, disk_budget, memory_snapshot, read_policy, require_memory
from resource_preflight import collect_storage_paths

ROOT = prepare_scope.PROJECT_ROOT
sg = prepare_scope.sg


def scope_preview(args, *, root: Path = ROOT) -> dict:
    """배치·다운로드 없이 초기 목록과 저장된 선택을 대조한다."""
    if args.smoke:
        if (args.scope or args.meeting or args.exclude_meeting or args.build_mode
                or args.data_kind or args.spec or getattr(args, 'document', [])
                or getattr(args, 'cr_pack', []) or getattr(args, 'mail_message', [])
                or args.release or args.mail_from or args.mail_until
                or args.min_company_tdocs is not None):
            raise Refused('--smoke는 고정한 소량 입력을 사용한다. 업무용 범위 옵션은 별도로 지정한다')
        return {'mode': 'smoke', 'selection': '고정한 대표 입력',
                'limits': '소량 통합 검증이며 업무용 범위 구축과 구분한다'}
    path = root / 'logs/common/bootstrap/scope.json'
    relative_file(root, path)
    previous = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    prepare_scope.validate_saved_scope(previous)
    if not args.scope and previous is None:
        raise Refused(prepare_scope.SCOPE_REQUIRED_MESSAGE)
    requested = dict((previous or {}).get('requested', {}))
    all_wgs = list(sg.axis.wgs_in(('RAN',), include_plenary=True))
    if args.scope:
        requested = {}
        for value in args.scope:
            wg, interval = prepare_scope.parse_scope(value)
            if wg not in all_wgs or wg in requested or (wg == 'TSG_RAN' and interval is not None):
                raise Refused('WG·중복 선택·회의 번호 범위를 확인한다')
            requested[wg] = interval
    wgs = [wg for wg in all_wgs if wg in requested]
    if set(requested) != set(wgs):
        raise Refused('저장된 범위에 지원하지 않는 WG가 있다')
    filters = {}
    if not args.scope and not args.meeting and not args.exclude_meeting:
        filters = (previous or {}).get('meeting_filters', {})
    for key, values in (('include', args.meeting), ('exclude', args.exclude_meeting)):
        for value in values:
            wg, separator, name = value.partition(':')
            if not separator or wg not in wgs or wg == 'TSG_RAN' or not name:
                raise Refused('선택 WG의 정확한 회의 폴더를 WG:폴더로 지정한다')
            names = filters.setdefault(wg, {}).setdefault(key, [])
            if name in names:
                raise Refused('같은 회의 폴더 조건을 두 번 지정했다')
            names.append(name)
    for group in filters.values():
        for names in group.values():
            names.sort()
    materials = prepare_scope.selected_materials(
        args, previous, wgs, requested, filters,
        sg.company_min_tdocs({'company_min_tdocs': args.min_company_tdocs}
                            if args.min_company_tdocs is not None else previous or {}))
    meetings = {}
    if materials.get('build_mode') != 'bounded' or bounded_scope.is_meeting_scope(materials):
        for wg in wgs:
            if wg == 'TSG_RAN':
                continue
            seed = root / f'scripts/common/bootstrap/seeds/meeting_list_{wg.lower()}.txt'
            relative_file(root, seed)
            names = sg.meeting_names(seed.read_text(encoding='utf-8'), wg)
            if bounded_scope.is_meeting_scope(materials):
                prepare_scope.validate_meeting_seed_range(names, wg, requested[wg])
            selected = sg.select_meetings(names, wg, requested[wg], filters.get(wg))
            if not selected:
                raise Refused(f'{wg}: 선택한 회의가 초기 목록에 없다')
            if bounded_scope.is_meeting_scope(materials):
                prepare_scope.validate_meeting_identities(selected, wg)
            meetings[wg] = {'count': len(selected), 'folders': selected}
    missing = sg.missing_scope_dependencies(wgs)
    if missing:
        raise Refused(f'함께 선택해야 할 WG가 있다: {missing}')
    state_path = root / 'logs/common/bootstrap/state.json'
    relative_file(root, state_path)
    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
    if not isinstance(state, dict):
        raise Refused('실행 상태는 JSON 객체여야 한다')
    minimum = sg.company_min_tdocs({'company_min_tdocs': args.min_company_tdocs}
                                  if args.min_company_tdocs is not None else previous or {})
    started = bool(state.get('context') or state.get('steps'))
    if (started and
            (previous is None or previous['requested'] != requested
             or previous.get('meeting_filters', {}) != filters
             or sg.company_min_tdocs(previous) != minimum
             or any(previous.get(key) != materials.get(key)
                    for key in ('build_mode', 'selection', 'namespace')))):
        hint = (' 기존 full 실행을 재개할 때는 새로 추가한 --build-mode를 생략한다.'
                if previous is not None and previous.get('build_mode') is None
                and materials.get('build_mode') == 'full' else '')
        raise Refused('실행기가 이미 기록한 범위를 유지한다. 다른 범위는 새 코드 사본에서 준비한다.' + hint)
    if (bounded_scope.is_meeting_scope(materials) and started
            and {wg: row['folders'] for wg, row in meetings.items()} != previous.get('meetings')):
        raise Refused('실행기가 이미 기록한 실제 회의 폴더 목록을 유지한다. 추가 회의는 별도 갱신 절차로 처리한다')
    bounded_specs = bounded_scope.is_spec_scope(materials)
    chosen = (bounded_scope.selected_documents({**materials, 'wgs': wgs, 'requested': requested,
                  'full': False, 'company_min_tdocs': minimum}) if bounded_specs else [])
    specification_count = len({(row['wg'], row['kind'], row['spec']) for row in chosen}) if bounded_specs else None
    counts = {'working_groups': len(wgs),
              'meeting_folders': sum(row['count'] for row in meetings.values()),
              'specifications': specification_count,
              'spec_release_pairs': len(chosen) if bounded_specs else None}
    if materials.get('selection', {}).get('data_kinds') == ['CR']:
        counts['cr_packs'] = len(materials['selection']['cr_packs'])
    elif materials.get('selection', {}).get('data_kinds') == ['email']:
        counts['email_messages'] = len(materials['selection']['mail']['messages'])
    return {'mode': materials.get('build_mode', 'full'), 'wgs': wgs,
            'requested': requested, 'meeting_filters': filters, 'meetings': meetings,
            'counts': counts, 'work_started': started,
            'counts_basis': '명시한 조건과 저장소에 포함된 회의 목록에서 계산한 수',
            **materials,
            'limits': ('명시한 회의 폴더에서 선택한 TDoc 또는 회의록 경로만 파싱·KG·벡터로 구축한다. '
                       '숫자 범위에는 같은 번호의 bis·전자회의 폴더도 포함하며, --meeting을 함께 주면 정확한 폴더와의 교집합을 고른다. '
                       'TDoc 수·수신량·소요 시간은 원격 목록 조회 전이라 미상이다. '
                       '참조된 다른 회의·규격은 자동 수집하지 않으며 TS·TR·CR·메일 전체 수집도 실행하지 않는다'
                       if bounded_scope.is_meeting_scope(materials) else
                       '명시한 TS·TR 규격과 해당 Release만 처리하는 전용 구축 경로. '
                       '자료별 선택을 교차곱으로 확대하지 않는다' if bounded_specs else
                       '명시한 CR 팩에서 선택 WG·Release의 문서 본문만 구축한다. TS 절 수정 관계는 TS 구축과 구분한다'
                       if materials.get('selection', {}).get('data_kinds') == ['CR'] else
                       '명시한 메일만 독립 그래프·벡터로 구축한다. 전체 스레드·TDoc 연결은 별도 범위에서 검증한다'
                       if materials.get('selection', {}).get('data_kinds') == ['email'] else
                       '회의 조건은 회의·TDoc 계열에 적용한다. TS·TR·CR·메일은 WG 범위이며 전체 CQ 선행 조건을 별도로 확인한다')}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument('--profile', choices=('cpu', 'gpu'))
    ap.add_argument('--smoke', action='store_true')
    for option in ('scope', 'meeting', 'exclude-meeting', 'spec', 'document', 'cr-pack', 'mail-message'):
        ap.add_argument('--' + option, action='append', default=[])
    ap.add_argument('--data-kind', action='append', choices=bounded_scope.KINDS, default=[])
    ap.add_argument('--release', action='append', type=int, default=[])
    ap.add_argument('--build-mode', choices=('full', 'bounded'))
    ap.add_argument('--mail-from')
    ap.add_argument('--mail-until')
    ap.add_argument('--min-company-tdocs', type=int)
    return ap


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        profile = select_profile(args.profile, bootstrap_directory=Path(__file__).resolve().parent)
        policy = read_policy()
        selection = scope_preview(args)
        venv = Path(__file__).resolve().parent / ('.venv-cpu' if profile == 'cpu' else '.venv')
        storage = collect_storage_paths(ROOT, venv, inspect_docker=False)
        disk = disk_budget([{'path': Path(path), 'required_bytes': None} for path in storage['paths'].values()],
                           minimum_free_bytes=policy['minimum_free_bytes'])
        memory = memory_snapshot()
        reserve_state = 'unrequested'
        failed = disk['state'] == 'blocked'
        if policy['minimum_available_bytes']:
            try:
                require_memory(0, minimum_available_bytes=policy['minimum_available_bytes'], snapshot=memory)
            except ResourceBudgetError as error:
                reserve_state, failed = str(error), True
            else:
                reserve_state = 'observed_reserve_available'
        maximum = {'state': 'unrequested' if policy['maximum_new_bytes'] is None else 'unknown',
                   'reason': 'persistent_run_baseline_pending'}
        if policy['maximum_new_bytes'] is not None and policy['disk_baselines']:
            budget = DiskBudget(minimum_free_bytes=policy['minimum_free_bytes'],
                                maximum_new_bytes=policy['maximum_new_bytes'], baselines=policy['disk_baselines'])
            try:
                measured = budget.check([{'path': Path(path), 'required_bytes': 0}
                                         for path in storage['paths'].values()])
            except ResourceBudgetError as error:
                measured = error.report
                failed = failed or measured['state'] == 'blocked'
            maximum = {'state': measured['state'], 'reason': 'inherited_baseline_current_usage_only',
                       'known_projected_new_bytes': measured['known_projected_new_bytes']}
        report = {'execute': False, 'writes': 0, 'network': 0,
                  'preview_kind': 'declared_selection_and_observed_resources',
                  'python': {'observed': sys.version.split()[0], 'required': 'CPython 3.10'},
                  'target': os.environ.get('SPECTRA_INSTALL_TARGET') or None, 'profile': profile,
                  'environment': 'scripts/common/bootstrap/.venv-cpu' if profile == 'cpu' else 'scripts/common/bootstrap/.venv',
                  'selection': selection, 'disk': disk, 'memory': memory, 'storage': storage,
                  'memory_reserve_state': reserve_state, 'maximum_growth': maximum,
                  'policy': {key: value for key, value in policy.items() if key != 'disk_baselines'},
                  'estimate': {'source_file_count': None, 'source_download_bytes': None,
                               'total_peak_bytes': None, 'peak_memory_bytes': None, 'processing_seconds': None,
                               'unmeasured_reason': '선택 자료를 처리하기 전입니다. 디스크 증가량, 최대 RAM, 소요 시간은 미측정입니다.',
                               'cpu_torch_wheel_bytes': CPU_TORCH['bytes'] if profile == 'cpu' else None},
                  'next': ('자원 관측과 중단 기준을 확인하고 같은 --preview 명령으로 다시 조회한다'
                           if failed else
                           '범위를 확인한 뒤 --preview를 빼고 --plan으로 환경 준비와 실제 단계 계획을 확인한다')}
        if not failed and selection.get('work_started'):
            report['next'] = ('run_bootstrap.py --status로 진행 상태를 확인하세요. '
                              '미완료 작업은 기존 범위와 자원 한도를 유지해 설치 안내 8절에 따라 재개하세요.')
        elif not failed and bounded_scope.is_tdoc_scope(selection):
            report['next'] = ('--preview를 --until bounded.meetings.urls --plan으로 바꿔 계획을 확인하세요. '
                              '목록 단계에서 파일 수와 디스크 여유를 확인하고 본문 수신 여부를 결정하세요. 수신량은 미측정입니다.')
        if args.smoke:
            import run_smoke
            try:
                smoke_profile = run_smoke.manifest(run_smoke.DEFAULT_MANIFEST)
                report['phase_coverage'] = run_smoke.phase_coverage(
                    smoke_profile, run_smoke.execution_steps(smoke_profile))
            except run_smoke.Refused as error:
                raise Refused(str(error)) from error
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2 if failed else 0
    except (Refused, ValueError, OSError) as exc:
        print(f'거절: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
