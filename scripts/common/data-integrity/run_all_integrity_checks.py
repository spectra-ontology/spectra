#!/usr/bin/env python3
"""run_all_integrity_checks.py — 무결성 검사의 실행·결과 요약 통합 실행기.

등록된 공용·기능 검사를 순서대로 실행하고, 검사별 종료 코드·요약·소요 시간을 출력한다.
기본 경로는 로컬 자료와 실행 중인 DB를 사용하는 검사를 포함한다.
--release는 배포 후보에 등록된 합성·정적 회귀 검사만 순차 실행한다.

실행 순서
---------
1. directory_policy (디렉터리·파일 이름, 문서 링크와 보존 원장을 검사)
2. compose_bind_paths (Docker Compose bind mount의 원본 경로가 존재하는지 검사)
3. absolute_paths (저장소 안의 파일을 가리키는 절대 경로 리터럴을 검사)
4. dead_code (호출되지 않는 함수 후보를 --strict로 검사)
5. axis_grammar (트리 루트 다음 경로가 실제 최상위 분기인지 검사)
6. axis_grammar_memory (저장소 밖 memory의 경로 문법을 참고용으로 보고)
7. corpus_extraction_residue (derived의 비문서 추출 잔여물을 검사)
8. corpus_bundle_loss (파서가 읽지 못한 코퍼스 문서 수를 저장한 기준값과 비교)
9. archive_format_mismatch (아카이브 확장자·실제 형식과 회수 여부를 검사)
10. meeting_archive_crc (회의 ZIP의 CRC·가독성을 검사하며, 검사 대상 0건이면 실패)
11. doc_conversion_debt (변환되지 않은 .doc를 사용하는 코드의 유무에 따라 분류)
12. source_slot_purity (원본 source 경로에 변환 결과가 섞였는지 검사)
13. derived_slot_accountability (derived 파일의 원본 이름 또는 생성 근거 선언을 검사)
14. tdoc_identifier_hygiene (파싱한 TDoc 식별자의 공백·비정규 문자를 검사)
15. baseline_drift (KG 실측 건수를 저장한 기준값과 비교)
16. meeting_consistency (KG·VDB 회의 이름을 정규화한 뒤 비교)
17. meeting_extractor_parity (Meeting 생성 코드와 참조 코드가 같은 추출 규칙을 쓰는지 검사)
18. dq_baseline_generator (DQ CQ 생성기·실측값·저장한 candidates의 일치를 검사)
19. backfill_patterns (backfill 출처와 고아 항목 분포를 보고하며, Neo4j 조회 실패 시 실패)
20. spec_residue (다른 WG에서 복사한 Spec 잔여 표기를 참고용으로 보고)
21. wg_table_integrity (WG별 조회 테이블의 중복 키와 잘못된 값을 검사)
22. broken_refs (문서의 STALE 경로 참조를 --strict로 검사)
23. broken_refs_memory (저장소 밖 memory의 깨진 경로 참조를 참고용으로 보고)
24. entity_coverage (Phase-3 엔터티 계층의 구현 범위를 검사)
25. script_header (새 스크립트의 모듈 헤더 일관성을 검사)
26. vid_references (Appendix A의 V-ID 정의와 본문 참조를 비교)
27. filename_versioning (파일 이름의 불필요한 _vN.py 판본 접미사를 검사)
28. multi_hop_coverage (답변의 다단계 참조 조회 패턴을 참고용으로 보고)
29. answer_audit (답변 산출물의 Rule 위반을 --strict로 검사)
30. doctrine_neutrality (시스템 프롬프트의 평가 사례·정답 누출 표현을 검사)
31. code_neutrality (게이트 코드의 비교 조건에 평가 사례 리터럴이 있는지 검사)
32. versioning_conformance (파일·온톨로지·설정의 판본 표기 규칙을 검사)
33. doc_inline_dates (문서 본문에 새로 추가된 날짜를 저장한 기준값과 비교)
34. track_vocabulary_leak (구축·기능 문서가 논문·특허 트랙 문서를 운영 근거로 참조하는지 검사)
35. feature_layer_coverage (기능 기획 사례가 필요한 계층을 다루는지 검사)
36. feature_corpus_boundary (기능 기획의 코퍼스 포함·제외 범위 표시를 검사)
37. feature_wi_binding (기능 기획의 WI 코드와 Release 범위 대응을 검사)
38. feature_absence_vocabulary (근거가 없는 이유를 정해진 용어로 구분하는지 검사)
39. feature_reader_contract (기능 기획의 구성과 용어가 독자에게 필요한 분류에 맞는지 검사)
40. feature_translation_lexicon (기능 기획의 한국어 용어를 검토한 용어집과 비교)
41. feature_decidability (행위 주체·수치 범위·완료 조건의 판정 가능성을 검사)
42. feature_span_provenance (기능 기획의 인용 본문을 실제 Qdrant 청크와 대조)
43. feature_flywheel_store (기능 기획 개선 기록의 건수·참조·등록 게이트를 검사)
44. answer_flywheel_store (답변 개선 기록의 선언 건수와 실제 항목 수를 비교)
45. feature_step_numbering (기능 기획 문서의 단계 번호를 실행기의 STEPS와 비교)
46. feature_docs_layout (기능 기획 문서 경로를 배치 규칙과 비교)
47. feature_judgment_output (기능 기획의 판정 행·색인·목차·담당 절 구성을 검사)
48. feature_constant_column (기능 기획 표의 판정 열이 모든 행에서 같은 값인지 검사)
49. embedding_token_budget (임베딩 길이 검사가 모델의 토큰 한도를 사용하는지 검사)
50. wg_example_fidelity (WG별 스크립트의 실행 예시 인자가 해당 WG를 가리키는지 검사)
51. config_knob_liveness (설정 키·로더 필드·사용 코드의 연결을 검사)
52. parsed_content_legibility (판독 실패 원장과 파싱 본문·VDB의 불일치를 검사)
53. spec_hub_identity (같은 규격이 KG의 단일 Spec 허브로 연결되는지 검사)
54. section_spec_number (Section.specNumber를 BELONGS_TO_SPEC 대상의 규격 번호와 비교)
55. meeting_regenerability (현재 입력으로 KG의 회의를 다시 생성할 수 있는지 검사)
56. unextracted_inputs (입력 ZIP에 아직 추출되지 않은 문서가 있는지 검사)
57. tdoc_input_coverage (입력 워크북의 TDoc 식별자를 Phase-1 산출물과 비교)
58. kg_parsed_tdoc_parity (파싱한 TDoc 식별자·회의 정보를 KG와 비교)
59. producer_artifact_naming (산출물 이름을 현재 생성 코드의 명명 규칙과 비교)
60. corpus_input_promotion (코퍼스의 TDoc 목록이 Phase-1 입력으로 반영됐는지 검사)
61. kg_output_parity (Phase-1 산출물과 KG의 식별자·관계가 같은지 검사)
62. promoted_report_identity (대표 회의록으로 선택한 파일의 원본 바이트와 분류를 검사)
63. tdoc_absence_accounting (입력 목록·파싱 산출물·KG에서 누락된 TDoc 식별자를 사유별로 분류)
64. resident_rule_pointers (상주 규칙이 가리키는 정본 문서·절·로드 조건을 검사)
65. tsg_axis_adoption (공용 코드의 TSG·WG 경로와 이름이 레지스트리를 따르는지 검사)
66. common_hub_consumers (공용 허브 모듈의 import와 공개 심볼 사용 여부를 검사)
67. feature_byproduct_layout (기능 기획의 로그·스크립트 경로와 등록 상태를 배치 규칙과 비교)
68. feature_ui_view (기능 기획 HTML의 본문 해시·자료 이름·구성 조각·링크를 검사)
69. feature_plan_audit (기능 기획 사례를 감사하되 --no-gates로 개별 게이트 재실행을 생략)
70. embedding_space_declaration (실제 컬렉션이 임베딩 레지스트리에 있고 차원이 같은지 검사)
71. retired_name_revival (폐기한 심볼이 정해진 소유자·파일 범위에 다시 정의됐는지 AST로 검사)
72. plaintext_credentials (운영 코드의 평문 자격증명 복제와 기본값을 검사)
73. kg_tdoc_identity (KG의 TDoc 식별자 중복과 기존 backfill·앵커 연결을 검사)
74. tdoc_number_issuer (파싱 산출물·KG의 TDoc 번호 발급 WG를 검사)
75. stage_dataflow_order (stages.yaml의 선언으로 데이터 생성·사용 순서를 검사)
76. (선택) vdb_tree_parity (--with-parity 선택 시 파싱 트리와 TDoc 컬렉션의 식별자 집합을 비교)
77. (선택) chunk_name_uniqueness (--with-parity 선택 시 파싱 트리의 청크 이름 중복을 검사)
78. (선택) cq_data_quality.run_all (--with-cq 선택 시 선언된 tier의 CQ 회귀 검사를 실행)

baseline_drift는 저장한 KG 기준값을 실제 DB와 비교한다.
dq_baseline_generator는 생성기가 같은 기준값을 재현하는지 확인한다.
두 검사는 저장 파일의 변경과 생성 코드의 변경을 각각 확인한다.

종료 상태
---------
기본 실행은 검사별 실패를 요약하며, 목록이 일치하면 종료 코드 0을 반환한다.
--strict는 검사 실패·시간 초과·실행 오류가 하나라도 있으면 종료 코드 1을 반환한다.
헤더 목록과 실행 목록이 다르면 나머지 검사도 수행한 뒤 모드와 관계없이 종료 코드 1을 반환한다.
시간 초과는 exit 124, 실행 오류는 exit 125로 기록하고 다음 검사를 실행한다.
두 상태는 위반 발견과 구분해 판정 없음으로 표시한다. 사용자 중단은 호출자에게 전파한다.
--release는 후보 파일의 SHA를 검사 전후 대조하며, 등록 검사 실패·시간 초과·빈 테스트 집합을 거절한다.

사용:
    python3 run_all_integrity_checks.py
    python3 run_all_integrity_checks.py --with-cq
    python3 run_all_integrity_checks.py --with-parity
    python3 run_all_integrity_checks.py --strict
    python3 run_all_integrity_checks.py --release --list
    python3 run_all_integrity_checks.py --release

Spec: docs/common/standards/ — 데이터 무결성 정책.
LLM 호출: 0건.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "scripts" / "common"
sys.path.insert(0, str(SCRIPTS_DIR / "common"))
from approved_cli_process import invoke  # noqa: E402

# 답변·기능 기획 검사는 scripts/capability를 기준으로 찾는다.
CAPABILITY_DIR = PROJECT_ROOT / "scripts" / "capability"


# 전체 컬렉션·대규모 파싱 자료·인용 본문을 조회하는 검사는 별도 제한 시간을 사용한다.
# 나머지 검사는 DEFAULT_TIMEOUT_S를 적용한다. 결과에는 실제 소요 시간과 한도를 함께 출력한다.
TOOL_TIMEOUT_S: dict[str, int] = {
    "vdb_tree_parity": 5400,
    "chunk_name_uniqueness": 5400,
    "parsed_content_legibility": 5400,
    "feature_span_provenance": 5400,
    "axis_grammar": 5400,
    # 보존 snapshot 원문과 전수 JSON 검사 실측이 기존 90분을 넘어 별도 한도를 둔다.
    "track_vocabulary_leak": 10800,
}
DEFAULT_TIMEOUT_S = 600


def run_tool(name: str, cmd: list[str], strict: bool) -> tuple[str, int, str, float]:
    """검사 한 개를 실행하고 (이름, 종료 코드, 출력 끝부분, 소요 초)를 반환한다.

    도구별 제한 시간을 적용한다. 시간 초과는 124, 실행·디코딩 오류는 125로 반환하며,
    사용자 중단은 전파한다. 표준출력·표준오류의 마지막 8줄과 소요 시간·한도를 출력한다.
    """
    limit = TOOL_TIMEOUT_S.get(name, DEFAULT_TIMEOUT_S)
    print(f"\n{'='*70}\n[run] {name}\n  cmd: {' '.join(cmd)}\n{'='*70}")
    started = time.perf_counter()
    try:
        result = invoke(
            cmd,
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=limit,
        )
    except subprocess.TimeoutExpired:
        print(f"  ⚠️  timeout (>{limit}s) — 돌지 못한 검사는 통과도 실패도 아니다")
        return name, 124, "timeout", time.perf_counter() - started
    except (OSError, UnicodeError) as exc:
        summary = f"실행 오류 — 판정이 없다: {exc}"
        print(f"  🔴 {summary}")
        return name, 125, summary, time.perf_counter() - started

    out = (result.stdout or "") + (result.stderr or "")
    # 마지막 8줄만 stdout에 표시 (각 도구 자체가 자세한 결과 출력)
    tail = "\n".join(out.strip().splitlines()[-8:])
    print(tail)

    elapsed = time.perf_counter() - started
    if result.returncode != 0:
        print(f"  🔴 {name} exit {result.returncode}  ({elapsed:.1f}s / 한도 {limit}s)")
    else:
        print(f"  ✅ {name} PASS  ({elapsed:.1f}s / 한도 {limit}s)")
    return name, result.returncode, tail, elapsed


def check_manifest(tools: list[tuple[str, list[str]]]) -> list[str]:
    """헤더와 실행 목록의 순서·이름 및 문서에서 인용한 모듈 이름을 검사한다.

    이번 실행에 선택되지 않은 선택 검사는 비교에서 제외한다.
    발견한 불일치 설명을 목록으로 반환하며, 일치하면 빈 목록을 반환한다.
    """
    doc = __doc__ or ""
    # 번호로 시작하는 줄만 항목으로 읽어 설명 문단과 구분한다.
    listed, optional, all_listed = [], set(), set()
    for ln in doc.splitlines():
        m = re.match(r"^\s*\d+\.\s+(.+)$", ln)
        if not m:
            continue
        rest = m.group(1)
        is_optional = rest.startswith("(선택)")
        name = re.sub(r"^\(선택\)\s*", "", rest).split()[0].split(".")[0]
        if is_optional:
            optional.add(name)
        listed.append(name)
        all_listed.add(name)
    running = [name for name, _ in tools]
    # 이번 실행에서 선택한 검사만 헤더 목록과 비교한다.
    listed = [n for n in listed if n not in optional or n in running]
    bad = []
    for i in range(max(len(listed), len(running))):
        a = listed[i] if i < len(listed) else "(목록에 없음)"
        b = running[i] if i < len(running) else "(실행하지 않음)"
        if a != b:
            bad.append(f"{i+1}번: 목록 {a} ↔ 실행 {b}")

    # 백틱으로 인용한 snake_case 이름이 검사 목록 또는 scripts의 모듈 이름인지 확인한다.
    # 기능별 스크립트도 포함하도록 scripts 전체에서 모듈 이름을 수집한다.
    known = set(all_listed) | {q.stem for q in (PROJECT_ROOT / "scripts").rglob("*.py")}
    for i, ln in enumerate(Path(__file__).read_text().splitlines(), 1):
        for tok in re.findall(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`", ln):
            if tok not in known:
                bad.append(f"{i}행: `{tok}` 은 게이트도 모듈도 아니다")
    return bad


def _python_tool(path: Path, *args: str) -> list[str]:
    """현재 가상환경 인터프리터로 지정한 도구와 인자를 실행한다."""
    return [sys.executable, str(path), *args]


def release_tools() -> list[tuple[str, list[str]]]:
    """배포 후보에서 순차 실행할 합성·정적 검사 명령을 반환한다. 운영 DB·모델은 실행하지 않는다."""
    discover = """import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path('scripts/common').resolve()))
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))

class ReleaseResult(unittest.TextTestResult):
    # A parent method with only skipped subtests receives no substantive outcome.
    # Successful subtests, ordinary outcomes and failed attempts each count the
    # active method once; class/module fixture callbacks do not start a method.
    def startTest(self, test):
        super().startTest(test)
        self.active_test = test
        self.active_executed = False

    def mark_executed(self, test):
        if test is getattr(self, 'active_test', None):
            self.active_executed = True

    def stopTest(self, test):
        self.executed_count = getattr(self, 'executed_count', 0) + int(self.active_executed)
        self.active_test = None
        super().stopTest(test)

    def addSuccess(self, test):
        self.mark_executed(test)
        super().addSuccess(test)

    def addFailure(self, test, err):
        self.mark_executed(test)
        super().addFailure(test, err)

    def addError(self, test, err):
        self.mark_executed(test)
        super().addError(test, err)

    def addExpectedFailure(self, test, err):
        self.mark_executed(test)
        super().addExpectedFailure(test, err)

    def addUnexpectedSuccess(self, test):
        self.mark_executed(test)
        super().addUnexpectedSuccess(test)

    def addSubTest(self, test, subtest, err):
        self.mark_executed(test)
        super().addSubTest(test, subtest, err)

loader = unittest.defaultTestLoader
suite = (loader.loadTestsFromNames(json.loads(sys.argv[2])) if sys.argv[2].startswith('[')
         else loader.discover(sys.argv[1], pattern=sys.argv[2]))
count = suite.countTestCases()
print('RELEASE_TEST_COUNT='+str(count), flush=True)
print('RELEASE_TEST_DISCOVERED_COUNT='+str(count), flush=True)
result = unittest.TextTestRunner(verbosity=1, resultclass=ReleaseResult).run(suite) if count else None
skipped = len(result.skipped) if result else 0
executed = getattr(result, 'executed_count', 0)
print('RELEASE_TEST_EXECUTED_COUNT='+str(executed), flush=True)
print('RELEASE_TEST_SKIPPED_COUNT='+str(skipped), flush=True)
sys.exit(2 if count == 0 else (0 if result.wasSuccessful() and executed > 0 else 1))
"""
    groups = [
        ('bootstrap_units', 'scripts/common/bootstrap'),
        ('common_units', 'scripts/common/common'),
        ('infra_units', 'scripts/common/infra'),
        ('vector_audit_units', 'scripts/common/validation'),
        ('ontology_document_units', 'scripts/common/validation/ontology_verification'),
        ('cr_collection_units', 'scripts/common/corpus-collection/src/scripts/change-requests'),
        ('corpus_email_units', 'scripts/common/corpus-collection/src/scripts/emails'),
        ('corpus_extraction_units', 'scripts/common/corpus-collection/src/scripts/extract'),
        ('corpus_spec_units', 'scripts/common/corpus-collection/src/scripts/specs'),
        ('resolution_vector_units', 'scripts/common/ontology'),
        ('entity_loading_units', 'scripts/common/ontology'),
        ('word_conversion_units', 'scripts/common/ontology'),
        ('formal_units', 'scripts/tsg/RAN/formal/common'),
        ('ts_structure_validation_units', 'scripts/tsg/RAN/formal/RAN1/phase-3/ts-parser'),
        ('cr_partial_output_units', 'scripts/tsg/RAN/formal/RAN4/phase-4/cr-parser'),
        ('tr_load_units', 'scripts/tsg/RAN/formal/RAN2/phase-5/neo4j'),
        ('tr_selected_scope_units', 'scripts/tsg/RAN/formal/RAN5/phase-5/tr-parser'),
        ('tr_selected_scope_ran2_units', 'scripts/tsg/RAN/formal/RAN2/phase-5/tr-parser'),
        ('domain_vocabulary_units', 'scripts/tsg/RAN/domain-vocab'),
        ('tr_vector_plan_units', 'scripts/tsg/RAN/formal/RAN1/phase-9'),
        ('tr_score_gate_units', 'scripts/tsg/RAN/formal/RAN5/phase-9'),
        ('ts_vector_plan_units', 'scripts/tsg/RAN/formal/RAN1/phase-7'),
        ('report_asset_units', 'scripts/tsg/RAN/formal/RAN4/phase-2'),
        ('report_units', 'scripts/capability/answer/reports'),
        ('tdoc_selection_units', 'scripts/tsg/RAN/formal/common/phase-6'),
        ('tdoc_validation_units', 'scripts/tsg/RAN/formal/RAN1/phase-6/validation'),
        ('tdoc_asset_units', 'scripts/tsg/RAN/formal/RAN3/phase-6/tdoc-parser'),
        ('tdoc_metadata_units', 'scripts/tsg/RAN/formal/RAN2/phase-6/metadata'),
        ('cr_download_units', 'scripts/tsg/RAN/formal/common/phase-0'),
        ('phase7_units', 'scripts/tsg/RAN/formal/common/phase-7'),
        ('meeting_update_units', 'scripts/tsg/RAN/formal/common/phase-10'),
        ('spec_update_units', 'scripts/tsg/RAN/formal/common/phase-11'),
        ('email_collection_units', 'scripts/tsg/RAN/email/common/phase-0'),
        ('email_kg_units', 'scripts/tsg/RAN/email/common/phase-1'),
        ('email_vector_units', 'scripts/tsg/RAN/email/common/phase-2'),
        ('email_anchor_units', 'scripts/tsg/RAN/email/common/phase-3'),
        ('email_distribution_units', 'scripts/tsg/RAN/email/common/phase-4'),
        ('email_injection_units', 'scripts/tsg/RAN/email/common/phase-5'),
        ('feature_distribution_units', 'scripts/capability/feature-planning'),
        ('answer_catalog_units', 'scripts/capability/answer/answer_pipeline'),
    ]
    # 이 프로필은 신규 설치에 필요한 공통 경계와 현재 갱신 경로를 검사한다.
    # 실제 토크나이저·개인 원본·기존 DB를 대조하는 개발 회귀는 별도 실행한다.
    common_procedural = ('test_archive_head', 'test_rar_archive', 'test_zip_names')
    common_separate = {'test_chunker_script_markup', 'test_chunker_identity',
                       'test_credentials', *common_procedural}
    common_cases = [path.stem for path in sorted((PROJECT_ROOT / 'scripts/common/common').glob('test_*.py'))
                    if path.stem not in common_separate]
    common_cases += ['test_chunker_script_markup.ChunkerScriptMarkupTests.' + name for name in (
        'test_blank_primary_body_uses_the_same_content_for_measurement_and_rewrite',
        'test_malformed_body_cannot_pass_as_an_empty_chunk',
        'test_producer_and_validator_reject_the_same_malformed_bodies_before_encoding',
        'test_custom_body_field_and_blank_fallback_keep_the_selected_original_key',
        'test_previously_split_chunks_keep_their_indices_when_no_new_split_occurs',
        'test_chunk_json_keeps_input_shape_and_rolls_back_invalid_serialization',
        'test_zero_overlap_character_windows_preserve_every_source_role',
    )]
    # 배포된 formal/common의 모든 단위 시험을 실행한다. 개발 전용 마이그레이션과
    # 이메일 분석 시험은 해당 기능 디렉터리에 두어 배포 범위와 함께 구분한다.
    patterns = {'common_units': json.dumps(common_cases), 'formal_units': 'test_*.py',
                'ts_structure_validation_units': 'test_selected_ts_validation.py',
                'cr_partial_output_units': 'test_fresh_partial_output.py',
                'vector_audit_units': json.dumps(['test_vdb_vector_integrity', 'test_vdb_auxiliary_provenance',
                                                 'test_wg_audits', 'test_chunk_quality_metadata']),
                'ontology_document_units': json.dumps(['test_ontology_semantics.DocConsistencyTests']),
                'corpus_email_units': 'test_email_processing_contracts.py',
                'corpus_extraction_units': 'test_nested_zip_publish.py',
                'corpus_spec_units': 'test_spec_verification.py',
                'resolution_vector_units': 'test_resolution_vectors.py',
                'entity_loading_units': 'test_load_feature_grounding.py',
                'word_conversion_units': 'test_native_word_conversion.py',
                'tr_load_units': 'test_tr_load_transaction.py',
                'tr_selected_scope_units': 'test_selected_tr_scope.py',
                'tr_selected_scope_ran2_units': 'test_selected_tr_scope.py',
                'domain_vocabulary_units': 'test_fresh_domain_vocabulary.py',
                'tr_vector_plan_units': 'test_selected_tr_plan.py',
                'tr_score_gate_units': 'test_generation_contracts.py',
                'ts_vector_plan_units': 'test_selected_plan_contracts.py',
                'report_asset_units': json.dumps(['test_report_publication', 'test_load_transaction']),
                'tdoc_selection_units': 'test_tdoc_selection.py',
                'tdoc_validation_units': 'test_validation_boundaries.py',
                'tdoc_asset_units': 'test_reparse_empty_artifacts.py',
                'tdoc_metadata_units': 'test_enrichment_boundaries.py',
                'cr_download_units': 'test_cr_download_completion.py',
                'feature_distribution_units': 'test_flywheel_distribution.py',
                'answer_catalog_units': json.dumps(['test_catalog_payloads', 'test_board_http_callers',
                                                   'test_board_fetch_chunks', 'test_board_workspace',
                                                   'test_board_write_retrieval_log'])}
    tools = [(name, [sys.executable, '-B', '-c', discover, directory, patterns.get(name, 'test_*.py')])
             for name, directory in groups]
    # WG 전용 분기를 각 환경에서 실행한다. 각 명령은 별도 프로세스에서 순차 실행된다.
    tools += [(f'archive_boundaries_ran{number}_units', [
        sys.executable, '-B', '-c',
        f"import os; os.environ['SPECTRA_TEST_WG'] = 'RAN{number}'\n" + discover,
        'scripts/tsg/RAN/formal/RAN1/phase-0', 'test_archive_execution_boundaries.py'])
        for number in range(1, 6)]
    # main()에서 판정하는 시험은 unittest discover가 실행하지 않으므로 직접 호출한다.
    tools += [(name.removeprefix('test_') + '_cases',
               _python_tool(SCRIPTS_DIR / 'common' / (name + '.py')))
              for name in common_procedural]
    tools += [(name.removeprefix('test_') + '_cases',
               _python_tool(PROJECT_ROOT / 'scripts/tsg/RAN/domain-vocab' / (name + '.py')))
              for name in ('test_apply_base_to_ran', 'test_audit_capability_mapping_coverage',
                           'test_domain_utils', 'test_extract_section_domains', 'test_merge_wg_synonyms')]
    tools += [
        ('cr_download_resume_cases', _python_tool(PROJECT_ROOT / 'scripts/tsg/RAN/formal/common/phase-0/test_cr_download_resume.py')),
        ('meeting_archive_cases', _python_tool(PROJECT_ROOT / 'scripts/tsg/RAN/formal/common/phase-0/test_inner_zip_extraction.py')),
        ('minutes_recognizer_cases', _python_tool(PROJECT_ROOT / 'scripts/tsg/RAN/formal/common/phase-10/test_minutes_recognizer.py')),
        ('meeting_transform_cases', _python_tool(PROJECT_ROOT / 'scripts/tsg/RAN/formal/common/phase-10/test_transform_routing.py')),
        ('qdrant_resume_cases', _python_tool(PROJECT_ROOT / 'scripts/tsg/RAN/formal/common/phase-10/test_qdrant_resume_identity.py')),
        ('meeting_embedding_space_cases', _python_tool(PROJECT_ROOT / 'scripts/tsg/RAN/formal/common/phase-10/test_embedding_space_gate.py')),
        ('embedding_space_cases', _python_tool(PROJECT_ROOT / 'scripts/tsg/RAN/formal/common/phase-11/test_embedding_space_gate.py')),
        ('answer_audit_units', _python_tool(PROJECT_ROOT / 'scripts/capability/answer/answer_pipeline/test_audit_gates.py', '--portable')),
        ('stage_order', _python_tool(SCRIPTS_DIR / 'bootstrap/check_input_stage_order.py')),
        ('resident_rule_pointer_cases', _python_tool(SCRIPTS_DIR / 'data-integrity/test_check_resident_rule_pointers.py')),
        ('stage_dataflow_cases', _python_tool(SCRIPTS_DIR / 'data-integrity/test_check_stage_dataflow_order.py')),
        ('config_consumer_cases', _python_tool(SCRIPTS_DIR / 'data-integrity/test_check_config_knob_liveness.py')),
        ('runner_cases', _python_tool(SCRIPTS_DIR / 'data-integrity/test_run_all_integrity_checks.py')),
    ]
    return tools


def release_binding(root: Path) -> str:
    """manifest의 모든 파일을 디스크 내용과 대조하고, 일치한 manifest의 SHA-256을 반환한다."""
    manifest = root / 'internal_release_manifest.json'
    raw = manifest.read_bytes()
    value = json.loads(raw)
    rows = [*value.get('files', []), *value.get('generated_files', [])]
    if not rows:
        raise ValueError('배포 manifest의 검사 대상이 0개입니다')
    seen = set()
    for row in rows:
        path = Path(row['path'])
        target = root / path
        if path.is_absolute() or '..' in path.parts or not target.resolve().is_relative_to(root.resolve()):
            raise ValueError('배포 manifest에 허용되지 않는 경로가 있습니다')
        if path.as_posix() in seen:
            raise ValueError('배포 manifest에 같은 경로가 두 번 등록되어 있습니다')
        seen.add(path.as_posix())
        member_sha = hashlib.sha256()
        with target.open('rb') as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b''):
                member_sha.update(block)
        if member_sha.hexdigest() != row['sha256']:
            raise ValueError(f'배포 파일이 manifest와 다릅니다: {path.as_posix()}')
    return hashlib.sha256(raw).hexdigest()


def run_release_profile(*, list_only: bool = False, report_path: Path | None = None) -> int:
    """후보 파일을 검사 전후 대조하고 선택한 회귀 검사의 결과를 반환한다. 실패가 있으면 종료 코드는 1이다."""
    tools = release_tools()
    if list_only:
        for name, command in tools:
            print(name + ': ' + ' '.join(command))
        return 0
    if report_path and report_path.exists():
        raise ValueError('검사 기록 경로가 이미 있습니다. 새 경로를 지정하세요')
    before = release_binding(PROJECT_ROOT)
    results = []
    old_bytecode = os.environ.get('PYTHONDONTWRITEBYTECODE')
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    try:
        for name, command in tools:
            # 각 검사를 순차 실행하기 전에 현재 가용 메모리를 출력한다.
            # 모델·DB 동작은 별도의 소량 구축 검증에서 확인한다.
            available = None
            memory = Path('/proc/meminfo')
            if memory.exists():
                for line in memory.read_text().splitlines():
                    if line.startswith('MemAvailable:'):
                        available = int(line.split()[1]) // 1024
            print(f'[resource] MemAvailable MiB: {available}', flush=True)
            _, code, _, elapsed = run_tool(name, command, True)
            results.append({'name': name, 'argv': command, 'exit_code': code,
                            'seconds': elapsed, 'available_memory_mib': available})
    finally:
        if old_bytecode is None:
            os.environ.pop('PYTHONDONTWRITEBYTECODE', None)
        else:
            os.environ['PYTHONDONTWRITEBYTECODE'] = old_bytecode
    after = release_binding(PROJECT_ROOT)
    passed = bool(results) and before == after and all(row['exit_code'] == 0 for row in results)
    report = {'schema': 1, 'candidate_manifest_sha256': before,
              'candidate_unchanged': before == after, 'passed': passed,
              'scope': 'synthetic_and_static_checks', 'live_db_model_smoke': 'not_run',
              'python': sys.version.split()[0], 'checks': results}
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with report_path.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if passed else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--release', action='store_true', help='배포 후보의 합성·정적 검사만 순차 실행')
    ap.add_argument('--list', action='store_true', help='--release의 실행 목록만 출력')
    ap.add_argument('--report', type=Path, help='--release 결과를 새 로컬 JSON 파일에 기록')
    ap.add_argument(
        "--with-cq",
        action="store_true",
        help="선언된 tier 전체 CQ data quality run_all도 같이 실행 (느림 — Neo4j 5 WG 컨테이너 필요)",
    )
    ap.add_argument(
        "--with-parity",
        action="store_true",
        help="적재 신원 검사도 같이 실행 — 트리↔컬렉션 대조와 트리 안 이름 유일성 "
             "(느림 — 5 컬렉션 전수 스크롤 + 트리 47만 문서 재읽기 + GB 단위 파싱 JSON)",
    )
    ap.add_argument(
        "--strict",
        action="store_true",
        help="하나라도 실패 시 exit 1",
    )
    args = ap.parse_args()
    if args.release:
        if args.with_cq or args.with_parity:
            ap.error('--release와 실DB 검사 옵션은 함께 사용하지 않습니다')
        try:
            return run_release_profile(list_only=args.list, report_path=args.report)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f'FAIL 배포 검사: {exc}', file=sys.stderr)
            return 1
    if args.list or args.report:
        ap.error('--list와 --report는 --release에 사용합니다')

    # 하위 검사도 현재 가상환경의 Python으로 실행한다.
    tools: list[tuple[str, list[str]]] = [
        (
            "directory_policy",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_directory_policy.py', '--strict'),
        ),
        (
            "compose_bind_paths",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_compose_bind_paths.py'),
        ),
        # 저장소 안의 파일을 가리키는 절대 경로 리터럴을 검사.
        (
            "absolute_paths",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_absolute_paths.py'),
        ),
        # 호출되지 않는 함수 후보를 --strict로 검사.
        (
            "dead_code",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_dead_code.py', '--strict'),
        ),
        (
            "axis_grammar",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_axis_grammar.py', '--strict'),
        ),
        # 저장소 밖 memory의 경로 문법을 참고용으로 보고.
        (
            "axis_grammar_memory",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_axis_grammar.py', '--target', 'memory'),
        ),
        (
            "corpus_extraction_residue",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_corpus_extraction_residue.py'),
        ),
        (
            "corpus_bundle_loss",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_corpus_bundle_loss.py'),
        ),
        # 아카이브 확장자·실제 형식과 회수 여부를 검사.
        (
            "archive_format_mismatch",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_archive_format_mismatch.py'),
        ),
        # 회의 ZIP의 CRC·가독성을 검사하며, 검사 대상 0건이면 실패.
        (
            "meeting_archive_crc",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_meeting_archive_crc.py'),
        ),
        # 변환되지 않은 .doc를 사용하는 코드의 유무에 따라 분류.
        (
            "doc_conversion_debt",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_doc_conversion_debt.py'),
        ),
        # 원본 source 경로에 변환 결과가 섞였는지 검사.
        (
            "source_slot_purity",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_source_slot_purity.py'),
        ),
        # derived 파일의 원본 이름 또는 생성 근거 선언을 검사.
        (
            "derived_slot_accountability",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_derived_slot_accountability.py'),
        ),
        # 파싱한 TDoc 식별자의 공백·비정규 문자를 검사.
        (
            "tdoc_identifier_hygiene",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_tdoc_identifier_hygiene.py'),
        ),
        (
            "baseline_drift",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'detect_baseline_drift.py'),
        ),
        # KG·VDB 회의 이름을 정규화한 뒤 비교.
        (
            "meeting_consistency",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_meeting_consistency.py'),
        ),
        # Meeting 생성 코드와 참조 코드가 같은 추출 규칙을 쓰는지 검사.
        (
            "meeting_extractor_parity",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_meeting_extractor_parity.py'),
        ),
        (
            "dq_baseline_generator",
            _python_tool(SCRIPTS_DIR / 'cq' / 'data-quality' / 'generate_candidates.py', '--verify-only'),
        ),
        (
            "backfill_patterns",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'detect_backfill_patterns.py'),
        ),
        (
            "spec_residue",
            _python_tool(SCRIPTS_DIR / 'validation' / 'spec_residue_audit.py'),
        ),
        # WG별 조회 테이블의 중복 키와 잘못된 값을 검사.
        (
            "wg_table_integrity",
            _python_tool(SCRIPTS_DIR / 'validation' / 'check_wg_table_integrity.py', '--strict'),
        ),
        # 문서의 STALE 경로 참조를 --strict로 검사.
        (
            "broken_refs",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_broken_refs.py', '--target', 'docs', '--strict'),
        ),
        # 저장소 밖 memory의 깨진 경로 참조를 참고용으로 보고.
        (
            "broken_refs_memory",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_broken_refs.py', '--target', 'memory'),
        ),
        # Phase-3 엔터티 계층의 구현 범위를 검사.
        (
            "entity_coverage",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'audit_entity_coverage.py'),
        ),
        # 새 스크립트의 모듈 헤더 일관성을 검사.
        (
            "script_header",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'audit_script_header.py', '--new-only', '--summary'),
        ),
        # Appendix A의 V-ID 정의와 본문 참조를 비교.
        (
            "vid_references",
            _python_tool(SCRIPTS_DIR / 'validation' / 'verify_vid_references.py', '--all', '--strict'),
        ),
        # 파일 이름의 불필요한 _vN.py 판본 접미사를 검사.
        (
            "filename_versioning",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'audit_filename_versioning.py', '--strict'),
        ),
        # 답변의 다단계 참조 조회 패턴을 참고용으로 보고.
        (
            "multi_hop_coverage",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'audit_multi_hop_coverage.py', '--all', '--summary'),
        ),
        # 답변 산출물의 Rule 위반을 --strict로 검사.
        (
            "answer_audit",
            _python_tool(CAPABILITY_DIR / 'answer' / 'answer_pipeline' / 'audit_answer.py', '--all', '--strict'),
        ),
        # 시스템 프롬프트의 평가 사례·정답 누출 표현을 검사.
        (
            "doctrine_neutrality",
            _python_tool(CAPABILITY_DIR / 'answer' / 'answer_pipeline' / 'audit_answer.py', '--doctrine-scan'),
        ),
        # 게이트 코드의 비교 조건에 평가 사례 리터럴이 있는지 검사.
        (
            "code_neutrality",
            _python_tool(CAPABILITY_DIR / 'answer' / 'answer_pipeline' / 'audit_answer.py', '--code-neutrality'),
        ),
        # 파일·온톨로지·설정의 판본 표기 규칙을 검사.
        (
            "versioning_conformance",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'audit_versioning_conformance.py', '--strict'),
        ),
        # 문서 본문에 새로 추가된 날짜를 저장한 기준값과 비교.
        (
            "doc_inline_dates",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'audit_doc_inline_dates.py', '--strict'),
        ),
        # 구축·기능 문서가 논문·특허 트랙 문서를 운영 근거로 참조하는지 검사.
        (
            "track_vocabulary_leak",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_track_vocabulary_leak.py', '--strict'),
        ),
        (
            "feature_layer_coverage",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_layer_coverage.py'),
        ),
        (
            "feature_corpus_boundary",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_corpus_boundary.py'),
        ),
        (
            "feature_wi_binding",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_wi_binding.py'),
        ),
        # 근거가 없는 이유를 정해진 용어로 구분하는지 검사.
        (
            "feature_absence_vocabulary",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_absence_vocabulary.py'),
        ),
        # 기능 기획의 구성과 용어가 독자에게 필요한 분류에 맞는지 검사.
        (
            "feature_reader_contract",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_reader_contract.py'),
        ),
        # 기능 기획의 한국어 용어를 검토한 용어집과 비교.
        (
            "feature_translation_lexicon",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_translation_lexicon.py'),
        ),
        # 행위 주체·수치 범위·완료 조건의 판정 가능성을 검사.
        (
            "feature_decidability",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_decidability.py'),
        ),
        # 기능 기획의 인용 본문을 실제 Qdrant 청크와 대조.
        (
            "feature_span_provenance",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_span_provenance.py'),
        ),
        # 기능 기획 개선 기록의 건수·참조·등록 게이트를 검사.
        (
            "feature_flywheel_store",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_flywheel_store.py'),
        ),
        # 답변 개선 기록의 선언 건수와 실제 항목 수를 비교.
        (
            "answer_flywheel_store",
            _python_tool(CAPABILITY_DIR / 'answer' / 'check_answer_flywheel_store.py'),
        ),
        # 기능 기획 문서의 단계 번호를 실행기의 STEPS와 비교.
        (
            "feature_step_numbering",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_step_numbering.py'),
        ),
        # 기능 기획 문서 경로를 배치 규칙과 비교.
        (
            "feature_docs_layout",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_docs_layout.py'),
        ),
        # 기능 기획의 판정 행·색인·목차·담당 절 구성을 검사.
        (
            "feature_judgment_output",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_judgment_output.py'),
        ),
        # 기능 기획 표의 판정 열이 모든 행에서 같은 값인지 검사.
        (
            "feature_constant_column",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_constant_column.py'),
        ),
        # 임베딩 길이 검사가 모델의 토큰 한도를 사용하는지 검사.
        (
            "embedding_token_budget",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_embedding_token_budget.py'),
        ),
        # WG별 스크립트의 실행 예시 인자가 해당 WG를 가리키는지 검사.
        (
            "wg_example_fidelity",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_wg_example_fidelity.py'),
        ),
        # 설정 키·로더 필드·사용 코드의 연결을 검사.
        (
            "config_knob_liveness",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_config_knob_liveness.py'),
        ),
        # 판독 실패 원장과 파싱 본문·VDB의 불일치를 검사.
        (
            "parsed_content_legibility",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_parsed_content_legibility.py', '--with-vdb'),
        ),
        # 같은 규격이 KG의 단일 Spec 허브로 연결되는지 검사.
        (
            "spec_hub_identity",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_spec_hub_identity.py'),
        ),
        # Section.specNumber를 BELONGS_TO_SPEC 대상의 규격 번호와 비교.
        (
            "section_spec_number",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_section_spec_number.py'),
        ),
        # 현재 입력으로 KG의 회의를 다시 생성할 수 있는지 검사.
        (
            "meeting_regenerability",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_meeting_regenerability.py'),
        ),
        # 입력 ZIP에 아직 추출되지 않은 문서가 있는지 검사.
        (
            "unextracted_inputs",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_unextracted_inputs.py'),
        ),
        # 입력 워크북의 TDoc 식별자를 Phase-1 산출물과 비교.
        (
            "tdoc_input_coverage",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_tdoc_input_coverage.py'),
        ),
        # 파싱한 TDoc 식별자·회의 정보를 KG와 비교.
        (
            "kg_parsed_tdoc_parity",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_kg_parsed_tdoc_parity.py'),
        ),
        # 산출물 이름을 현재 생성 코드의 명명 규칙과 비교.
        (
            "producer_artifact_naming",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_producer_artifact_naming.py'),
        ),
        # 코퍼스의 TDoc 목록이 Phase-1 입력으로 반영됐는지 검사.
        (
            "corpus_input_promotion",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_corpus_input_promotion.py'),
        ),
        # Phase-1 산출물과 KG의 식별자·관계가 같은지 검사.
        (
            "kg_output_parity",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_kg_output_parity.py'),
        ),
        # 대표 회의록으로 선택한 파일의 원본 바이트와 분류를 검사.
        (
            "promoted_report_identity",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_promoted_report_identity.py'),
        ),
        # 입력 목록·파싱 산출물·KG에서 누락된 TDoc 식별자를 사유별로 분류.
        (
            "tdoc_absence_accounting",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_tdoc_absence_accounting.py'),
        ),
        # 상주 규칙이 가리키는 정본 문서·절·로드 조건을 검사.
        (
            "resident_rule_pointers",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_resident_rule_pointers.py'),
        ),
        # 공용 코드의 TSG·WG 경로와 이름이 레지스트리를 따르는지 검사.
        (
            "tsg_axis_adoption",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_tsg_axis_adoption.py'),
        ),
        # 공용 허브 모듈의 import와 공개 심볼 사용 여부를 검사.
        (
            "common_hub_consumers",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_common_hub_consumers.py'),
        ),
        # 기능 기획의 로그·스크립트 경로와 등록 상태를 배치 규칙과 비교.
        (
            "feature_byproduct_layout",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_byproduct_layout.py'),
        ),
        # 기능 기획 HTML의 본문 해시·자료 이름·구성 조각·링크를 검사.
        (
            "feature_ui_view",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'check_feature_ui_view.py'),
        ),
        # 기능 기획 사례를 감사하되 --no-gates로 개별 게이트 재실행을 생략.
        (
            "feature_plan_audit",
            _python_tool(CAPABILITY_DIR / 'feature-planning' / 'audit_feature_plan.py', '--no-gates'),
        ),
        # 실제 컬렉션이 임베딩 레지스트리에 있고 차원이 같은지 검사.
        (
            "embedding_space_declaration",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_embedding_space_declaration.py'),
        ),
        # 폐기한 심볼이 정해진 소유자·파일 범위에 다시 정의됐는지 AST로 검사.
        (
            "retired_name_revival",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_retired_name_revival.py'),
        ),
        # 운영 코드의 평문 자격증명 복제와 기본값을 검사.
        (
            "plaintext_credentials",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_plaintext_credentials.py'),
        ),
        # KG의 TDoc 식별자 중복과 기존 backfill·앵커 연결을 검사.
        (
            "kg_tdoc_identity",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_kg_tdoc_identity.py'),
        ),
        # 파싱 산출물·KG의 TDoc 번호 발급 WG를 검사.
        (
            "tdoc_number_issuer",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_tdoc_number_issuer.py'),
        ),
        # stages.yaml의 선언으로 데이터 생성·사용 순서를 검사.
        (
            "stage_dataflow_order",
            _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_stage_dataflow_order.py'),
        ),
    ]

    # 자료 전체를 읽는 식별자 대조는 --with-parity를 선택했을 때 실행한다.
    if args.with_parity:
        tools.append(
            (
                "vdb_tree_parity",
                _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_vdb_tree_parity.py'),
            )
        )
        # 동일 옵션으로 기준 파싱 트리의 청크 이름 중복도 확인한다.
        tools.append(
            (
                "chunk_name_uniqueness",
                _python_tool(SCRIPTS_DIR / 'data-integrity' / 'check_chunk_name_uniqueness.py'),
            )
        )

    if args.with_cq:
        tools.append(
            (
                "cq_data_quality",
                _python_tool(SCRIPTS_DIR / 'cq' / 'data-quality' / 'run_all.py'),
            )
        )

    # 목록 불일치는 기록하되 모든 검사를 실행한 뒤 종료 코드 1로 반환한다.
    drift = check_manifest(tools)
    if drift:
        print("🔴 검사 실행 순서 또는 문서의 검사 이름이 실제 목록과 다릅니다. 목록을 확인하세요.")
        for line in drift:
            print(f"    {line}")

    results: list[tuple[str, int, float]] = []
    for name, cmd in tools:
        n, code, _, elapsed = run_tool(name, cmd, args.strict)
        results.append((n, code, elapsed))

    print(f"\n{'='*70}\n=== 통합 무결성 게이트 요약 ===\n{'='*70}")
    failed = 0
    timed_out: list[str] = []
    for name, code, elapsed in results:
        marker = "✅" if code == 0 else "🔴"
        limit = TOOL_TIMEOUT_S.get(name, DEFAULT_TIMEOUT_S)
        note = {124: "  시간 초과로 검사를 완료하지 못했습니다.",
                125: "  실행 오류로 검사를 완료하지 못했습니다."}.get(code, "")
        print(f"  {marker} {name:<20s} exit={code}  {elapsed:7.1f}s / 한도 {limit}s{note}")
        if code != 0:
            failed += 1
        if code == 124:
            timed_out.append(name)

    if drift:
        print(f"  🔴 {'manifest_drift':<20s} 헤더의 검사 목록과 {len(drift)}건 불일치")
        failed += 1

    print(f"\n총 {len(results)}건 / 실패 {failed}건")
    if timed_out:
        # 시간 초과도 실패 수에 포함하며, 판정이 없는 항목을 별도로 표시한다.
        print(
            f"  └ 그중 {len(timed_out)}건은 시간 초과로 결과를 확인하지 못했습니다: {', '.join(timed_out)}"
        )

    if drift:
        return 1
    if args.strict and failed > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
