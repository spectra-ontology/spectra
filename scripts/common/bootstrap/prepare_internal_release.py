#!/usr/bin/env python3
"""prepare_internal_release.py — 사내용 소스 후보를 선별하고 의존 진단을 남긴다.

Spec: docs/common/process/internal_deployment_readiness.md 작업 2 · 5절.
Cycle: 로컬 소스 후보 선별과 독립적인 인수 상태 기록.
배경: 개발 호스트의 데이터·개인 환경·연구 이력을 배포 코드와 분리한다.
사용: python3 scripts/common/bootstrap/prepare_internal_release.py [--output 새_폴더] [--archive 새.tar.gz]
LLM 호출: 0건. 네트워크·DB·커밋·업로드 없이 파일을 검사하고 명시한 새 폴더만 만든다.

기본은 쓰기 없는 JSON 계획이다. 후보 생성은 설치·기능 인수와 다른 상태이며,
정적 import/명령/읽기/문서 링크의 미해결 항목을 숨기지 않는다. 동적 경로와
개인정보의 의미 검토는 이 검사만으로 닫히지 않는다.
"""
from __future__ import annotations

import argparse
import ast
import configparser
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import gzip
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tokenize
from urllib.parse import unquote
from xml.etree import ElementTree


SOURCE_ROOTS = (
    "scripts/common", "scripts/tsg", "scripts/capability",
    "ontology/schema", "ontology/shapes", "ontology/config",
)
DOC_SEEDS = (
    "docs/common/process/internal_distribution_guide.md",
    "docs/common/process/internal_project_overview.md", "docs/common/process/internal_user_manual.md",
    "docs/common/process/internal_install_guide.md", "docs/common/process/internal_agent_guide.md",
    "docs/common/process/internal_ontology_guide.md", "docs/common/process/internal_deployment_readiness.md",
    "docs/common/process/internal_agent_workflow.md",
    "docs/common/process/internal_embedding_guide.md",
    "docs/common/process/internal_components.md",
    "docs/common/process/spectra_operations_rulebook.md",
    "docs/tsg/build/standards/extraction_policy.md",
    "docs/tsg/build/standards/reembedding_policy.md",
    "docs/tsg/RAN/domain-vocab/integration_policy.md",
    "docs/common/standards/record_keeping_standard.md", "docs/common/standards/path_standard.md",
    "ontology/input/README.md",
)
DOC_PREFIXES = (
    "docs/capability/answer/standards", "docs/capability/answer/flywheel/lessons",
    "docs/capability/answer/reports", "docs/capability/feature-planning/steps",
    "docs/capability/feature-planning/flywheel/lessons",
)
AGENT_SKILLS = ("spectra-answer", "flywheel-cycle")
REPOSITORY_READMES = ("README.md", "README.ko.md")
ENGLISH_DOCS = "docs/en/"
REPOSITORY_README_ASSET = "docs/common/process/assets/distribution-guide/first-use.en.svg"
DOCUMENT_ASSETS = frozenset(
    f"docs/common/process/assets/{folder}/{name}.png"
    for folder, names in (
        ("project-overview", ("standards-knowledge", "evidence-workflow", "improvement-cycle")),
        ("distribution-guide", ("source-and-local", "first-use", "update-paths")),
    )
    for name in names
)
DOCUMENT_ASSET_SOURCES = frozenset(
    f"docs/common/process/assets/distribution-guide/{name}.svg"
    for name in ("first-use", "update-paths")
)
LOCALIZED_DOCUMENT_ASSETS = {path: path.removesuffix(".png") + ".en.svg" for path in DOCUMENT_ASSETS}
DOCUMENT_ASSET_SOURCES |= frozenset(LOCALIZED_DOCUMENT_ASSETS.values())
ROOT_FILES = (".env.example", ".python-version", "LICENSE",
              *(f".claude/skills/{name}/SKILL.md" for name in AGENT_SKILLS))
ALLOWED_SUFFIXES = {".py", ".sh", ".md", ".yaml", ".yml", ".json", ".ttl", ".txt", ".toml", ".lock", ".css", ".js", ".html", ".cypher", ".rq", ".sparql"}
EXCLUDED_PARTS = {
    ".git", ".venv", ".venv-cpu", ".venv311", "venv", "__pycache__", "node_modules", "publication",
    "paper", "papers", "patent", "patents",
    "cases", "cycles", "evaluation", "evaluations", "pending-tasks", "prestudy", "survey",
    "migration", "migrations", "results", "snapshots", "answers", "answers-snapshot",
    "data", "logs", "vectordb",
}
EXCLUDED_NAMES = {
    "migrate_to_release_aware.py", "clean_stamps.py", "clean_docstrings.py",
    "clean_doc_bodies.py", "fix_script_headers.py", "score_answers.py",
    "release_provenance_cache.json", "daily_etsi_archives.sh",
    "incremental_state.json", "phase11_state.json", "cr_domain_index.json", "section_domain_mapping.json",
    "domain_synonyms.json", "domain_synonyms_merged.json", "tr_new_domains.json",
    "feature_catalog_auto.yaml", "rule33_replay_source_ledger.json",
    "03_migrate_identity_vectors.py",
}
GENERATED_DOMAIN_CONFIGS = {"domain_synonyms.json", "domain_synonyms_merged.json", "tr_new_domains.json"}
GENERATED_SOURCE_CONTEXT_PLAN = "ontology/config/ts_source_context_splits.json.gz"
EMPTY_TS_SOURCE_CONTEXT_PLAN = {
    "schema": "reviewed-source-context-splits", "records": [], "sourceSections": [],
}
REVIEWED_CONTENT_POLICY = "scripts/common/bootstrap/seeds/distribution_privacy.json"
# Source-review outputs stay on their own PC, including those stored in config/.
LOCAL_REVIEW_TEMPLATES = {
    "ontology/config/feature_grounding_assertions.json": {
        "schemaVersion": 1, "catalogVersion": "local", "reviewStatus": "awaiting_local_review",
        "featureAliases": {}, "capabilityAliases": {}, "rejectedCapabilityMentions": {}, "assertions": []},
    "ontology/config/procedure_source_assessments.json": {
        "version": "local", "reviewStatus": "awaiting_local_review", "assessments": []},
    "ontology/config/ts_source_context_scopes.json": {"schema": "ts-source-context-scope/1", "cases": []},
    "ontology/config/tr_source_identity_resolutions.json": {"schema": 1, "resolutions": []},
    "ontology/config/tsg/RAN/email/common/e5_direct_channel_questions.json": {
        "schema": 1, "reviewStatus": "awaiting_local_review", "examples": []},
}
LOCAL_REVIEW_OUTPUTS = {*LOCAL_REVIEW_TEMPLATES, "ontology/config/feature_catalog_evidence.json"}
EXCLUDED_PREFIXES = ("baseline_snapshot_", "benchmark_", "evaluate_")
REQUIRED_OPERATIONAL_TOOLS = {
    "scripts/capability/answer/answer_pipeline/evaluate_evolution.py",
}
EXCLUDED_DEPLOYMENT_FILES = {
    'docs/tsg/RAN/email/RAN1/phase-1/step1_execution.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-1/step1_spec_verification.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-2/step2_execution.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-2/step2_spec_verification.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-3/step3_s0_prestudy.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-3/step3_spec_verification.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-4/step4_s0_prestudy.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-4/step4_spec_verification.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-5/step5_s0_prestudy.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    'docs/tsg/RAN/email/RAN1/phase-5/step5_spec_verification.md':
        "historical email execution, measurement or handoff record; current design and CQ contracts remain included",
    "scripts/common/corpus-collection/docs/data-status-report.md":
        "historical collection-PC counts and verification narrative; each PC records its own current collection status",
    "scripts/common/corpus-collection/docs/survey-report.md":
        "historical corpus analysis output; current collection procedures and the supported survey tool remain included",
    "scripts/common/corpus-collection/docs/changelog.md":
        "historical collection-PC execution and review log; current operating procedures retain the applicable lessons",
    "docs/capability/answer/standards/evidence_followup.md":
        "historical local answer/evaluation audit; current maintenance procedures are in the user manual",
    'scripts/tsg/RAN/formal/common/phase-7/audit_ts_split_foreign_keys.py':
        "local populated-vector migration or its audit regression; fresh builds use the shipped current producers",
    'scripts/tsg/RAN/formal/common/phase-7/reconcile_asn1_fragments.py':
        "local populated-vector migration or its audit regression; fresh builds use the shipped current producers",
    'scripts/tsg/RAN/formal/common/phase-7/reconcile_ts_chunk_metadata.py':
        "local populated-vector migration or its audit regression; fresh builds use the shipped current producers",
    'scripts/tsg/RAN/formal/common/phase-7/reconcile_ts_source_context_split.py':
        "local populated-vector migration or its audit regression; fresh builds use the shipped current producers",
    'scripts/tsg/RAN/formal/common/phase-7/test_reconcile_asn1_fragments.py':
        "local populated-vector migration or its audit regression; fresh builds use the shipped current producers",
    'scripts/tsg/RAN/formal/common/phase-7/test_ts_chunk_metadata.py':
        "local populated-vector migration or its audit regression; fresh builds use the shipped current producers",
    'scripts/tsg/RAN/formal/common/phase-7/test_ts_publication_preflight.py':
        "local populated-vector migration or its audit regression; fresh builds use the shipped current producers",
    'scripts/tsg/RAN/formal/common/phase-7/test_ts_source_context_reconciliation.py':
        "local populated-vector migration or its audit regression; fresh builds use the shipped current producers",

    "scripts/tsg/RAN/formal/common/phase-7/reconcile_ie_description_math.py":
        "repairs legacy populated IE vectors; fresh installations use the current description producer",
    "scripts/tsg/RAN/formal/common/phase-7/reconcile_ts_search_presentation.py":
        "repairs existing TS vectors from locally reviewed preimage plans; fresh installations use the current source renderer",
    "scripts/tsg/RAN/formal/common/phase-7/reconcile_ts_source_scopes.py":
        "repairs existing TS release partitions from local historical plans; fresh installations derive source scopes during parsing",
    "scripts/tsg/RAN/formal/common/phase-7/test_reconcile_ts_search_presentation.py":
        "regression for the excluded historical TS repair tool; current source renderer tests remain included",
    "scripts/tsg/RAN/formal/common/phase-7/test_reconcile_ts_source_scopes.py":
        "regression for the excluded historical TS partition repair; current producer source-scope tests remain included",
    "scripts/capability/answer/answer_pipeline/test_score_input_binding.py":
        "evaluation worksheet regression requires excluded score_answers.py; no bootstrap or runtime caller",
    "scripts/common/data-integrity/test_review_boundaries.py":
        "development review regression imports excluded comment/docstring cleaners; runtime audit modules remain included",
    "scripts/common/data-integrity/test_clean_stamps_shell.py":
        "development shell-comment cleaner regression dynamically imports excluded clean_stamps.py; no runtime caller",
    "scripts/capability/feature-planning/test_feedback_replay.py":
        "historical replay requires private Git objects and excluded private case bodies",
    "scripts/common/data-integrity/check_source_write_discipline.py":
        "development source maintenance checks current aria2c producers and local interrupted-write traces; no bootstrap or runtime caller",
    "scripts/common/corpus-collection/src/scripts/extract/verify_all.py":
        "alternate collection extraction-cache statistics leaf; no bootstrap or runtime caller",
    "scripts/common/corpus-collection/src/scripts/extract/verify_nested_zips.py":
        "alternate collection nested-ZIP member verification leaf; no bootstrap or runtime caller",
    "scripts/common/corpus-collection/src/scripts/meetings/ran2/collect_urls.py":
        "alternate collection meeting collector leaf; formal bootstrap producer is retained",
    "scripts/common/corpus-collection/src/scripts/meetings/ran3/collect_urls.py":
        "alternate collection meeting collector leaf; formal bootstrap producer is retained",
    "scripts/common/corpus-collection/src/scripts/meetings/ran4/analyze_missing.py":
        "alternate collection missing-file helper leaf; formal helper is retained",
    "scripts/common/corpus-collection/src/scripts/meetings/ran4/collect_urls.py":
        "alternate collection meeting collector leaf; formal bootstrap producer is retained",
    "scripts/common/corpus-collection/src/scripts/meetings/ran5/analyze_missing.py":
        "alternate collection missing-file helper leaf; formal helper is retained",
    "scripts/common/corpus-collection/src/scripts/meetings/ran5/collect_urls.py":
        "alternate collection meeting collector leaf; formal bootstrap producer is retained",
}
GENERATED_ROOTS = ("data/", "logs/", "vectordb/", "ontology/input/", "ontology/output/", "ontology/intermediate/")
REPLACED_INDEXES = {*REPOSITORY_READMES, "docs/README.md", "CLAUDE.md", "AGENTS.md",
                    GENERATED_SOURCE_CONTEXT_PLAN,
                    "docs/tsg/build/standards/tr_source_evidence_contract.md",
                    "docs/tsg/build/standards/data_collection_scope.md",
                    "ontology/config/README.md",
                    "ontology/config/FEATURE_CATALOG_README.md",
                    "docs/capability/answer/cases/README.md",
                    "scripts/capability/feature-planning/README.md",
                    "scripts/tsg/RAN/domain-vocab/README.md",
                    "scripts/common/data-integrity/README.md",
                    "docs/capability/answer/cases/sr_standards_board/PROMPT_TEMPLATE_fresh_session.md",
                    *(Path(name).with_suffix(".example.json").as_posix() for name in LOCAL_REVIEW_TEMPLATES)}
MARKDOWN_LINK = re.compile(r"\[[^\]\n]+\]\(((?:[^()]|\([^()]*\))*)\)")
IMPORT_TO_DIST = {
    "bs4": "beautifulsoup4", "dateutil": "python-dateutil", "docx": "python-docx",
    "dotenv": "python-dotenv", "PIL": "pillow", "yaml": "pyyaml", "sklearn": "scikit-learn",
    "libarchive": "libarchive-c", "fontTools": "fonttools", "fitz": "pymupdf",
    "pptx": "python-pptx",
}
# Native recovery runs in a subprocess using Ubuntu's Python/LibreOffice bridge.
# These imports are OS dependencies only at this exact source boundary.
NATIVE_WORD_SOURCE = "scripts/tsg/RAN/formal/common/native_word_conversion.py"
SYSTEM_PYTHON_BRIDGES = {
    NATIVE_WORD_SOURCE: {
        "interpreter": "/usr/bin/python3",
        "os_packages": ("python3-uno",),
        "imports": ("uno", "com.sun.star.beans"),
        "probe": ("import uno; from com.sun.star.beans import PropertyValue; "
                  "assert uno.getComponentContext() is not None; PropertyValue()"),
    },
}
# 일치한 값은 출력하지 않고 파일·줄·분류만 기록한다.
SENSITIVE_PATTERNS = {
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "credential_token": re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|hf_[A-Za-z0-9]{20,}|gh[opusr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16}|AIza[\w-]{30,})\b"),
    "personal_email": re.compile(r"\b[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@(?!(?:example\.(?:com|org|net)|localhost)\b)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\b"),
    "personal_home_path": re.compile(r"/(?:home|Users)/[A-Za-z0-9_.-]+/"),
}
REPO_LITERAL = re.compile(r"^(?:scripts|docs|ontology|data|logs|vectordb)/[^\n\r]+$")
REPO_TEXT_PATH = re.compile(r"(?:scripts|docs|ontology)/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:py|sh|json|yaml|yml|ttl|md|txt)")
READ_METHODS = {"read_text", "read_bytes", "open", "load_file", "parse_file"}


def system_python_bridge(path: Path, module: str, root: Path) -> dict | None:
    """Resolve only an explicitly declared source/module pair to an OS bridge."""
    try:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
    bridge = SYSTEM_PYTHON_BRIDGES.get(relative)
    return bridge if bridge and module in bridge.get("imports", ()) else None


def exclusion(path: PurePosixPath, directory: bool = False) -> str | None:
    """허용 뿌리 안에서도 실행 이력·개인 자료·일회성 도구를 제외한다."""
    if path.as_posix() in LOCAL_REVIEW_OUTPUTS:
        return "local_source_review_output"
    if path.as_posix() in EXCLUDED_DEPLOYMENT_FILES:
        return "development_or_private_history_only"
    if any(part in EXCLUDED_PARTS for part in path.parts):
        return "excluded_directory"
    if path.as_posix().startswith("docs/common/baselines/") and not directory and path.name != "README.md":
        return "host_baseline"
    if not directory and path.name.endswith("_measured_results.md"):
        return "host_measurement"
    if path.parts[0] == "docs" and "reports" in path.parts and not directory and path.name not in {"README.md", "report_catalog.md"} and not path.name.endswith("_guide.md"):
        return "historical_report"
    if "email" in path.parts and any(x in path.parts for x in ("phase-6", "phase-7")):
        return "email_analysis_only"
    if path.name in EXCLUDED_NAMES or (
            path.name.startswith(EXCLUDED_PREFIXES)
            and path.as_posix() not in REQUIRED_OPERATIONAL_TOOLS):
        return "maintenance_or_research_only"
    if path.name.startswith((".env", ".DS_Store", "~$", "._")) and path.name != ".env.example":
        return "private_or_temporary"
    if path.name.endswith((".bak", ".tmp", ".pyc", ".pyo", ".pem", ".key", ".p12", ".pfx", "~")):
        return "private_or_generated"
    if (not directory and path.suffix.lower() not in ALLOWED_SUFFIXES
            and path.as_posix() not in (*ROOT_FILES, *DOCUMENT_ASSETS, *DOCUMENT_ASSET_SOURCES)):
        return "unreviewed_file_type"
    return None


def english_document(ko: str) -> str | None:
    """Map the published Korean Markdown path to its English companion."""
    if ko == REPOSITORY_READMES[1]:
        return REPOSITORY_READMES[0]
    if not ko.endswith(".md") or ko.startswith(ENGLISH_DOCS) or ko == REPOSITORY_READMES[0]:
        return None
    if ko.startswith(".agents/skills/"):
        # Distribution generates the Codex copy from the Claude skill's bytes.
        ko = ".claude/" + ko.removeprefix(".agents/")
    if ko.startswith("docs/"):
        return ENGLISH_DOCS + ko.removeprefix("docs/")
    if ko in {"AGENTS.md", "CLAUDE.md"} or ko.startswith(
        ("scripts/", "ontology/", ".claude/skills/")
    ):
        return ENGLISH_DOCS + "reference/" + ko.removeprefix(".claude/")
    return None


def bilingual_document_coverage(paths: set[str]) -> tuple[set[str], set[str]]:
    """Return missing English counterparts and English files without a source."""
    available = {name for name in paths if name.startswith(ENGLISH_DOCS)}
    expected = {english for name in paths if (english := english_document(name))}
    return expected - paths, available - expected


def discover(root: Path) -> tuple[list[Path], list[dict]]:
    """git index 밖의 필수 모듈도 디스크에서 찾고 symlink는 따라가지 않는다."""
    selected: set[Path] = set()
    excluded: list[dict] = []
    # The generated English README is not on the Markdown link walk yet.
    for name in (*ROOT_FILES, *DOC_SEEDS, REPOSITORY_README_ASSET):
        p = root / name
        if p.is_file() and safe_source_path(root, p):
            selected.add(p)
    for name in (*SOURCE_ROOTS, *DOC_PREFIXES):
        base = root / name
        if not base.is_dir() or not safe_source_path(root, base):
            continue
        for folder, dirs, files in os.walk(base, followlinks=False):
            for d in list(dirs):
                p = Path(folder) / d
                reason = "symlink" if p.is_symlink() else exclusion(PurePosixPath(p.relative_to(root).as_posix()), directory=True)
                if reason:
                    dirs.remove(d)
                    excluded.append({"path": p.relative_to(root).as_posix() + "/", "reason": reason})
            for name in files:
                p = Path(folder) / name
                rel = p.relative_to(root).as_posix()
                reason = "symlink" if p.is_symlink() else exclusion(PurePosixPath(rel))
                if rel in REPLACED_INDEXES:
                    reason = "generated_deployment_index"
                if reason:
                    excluded.append({"path": rel, "reason": reason})
                elif p.is_file():
                    selected.add(p)
    # Follow detailed document references only from the supported entrypoints.
    # Directory-wide indexes are generated for this bundle instead of importing
    # their research/history links. Runtime references are still diagnosed below.
    pending = [p for p in selected if p.suffix == ".md"]
    visited = set()
    while pending:
        p = pending.pop()
        if p in visited:
            continue
        visited.add(p)
        for value in MARKDOWN_LINK.findall(p.read_text(encoding="utf-8", errors="replace")):
            if value.startswith(("http:", "https:", "mailto:", "#")):
                continue
            raw_target = p.parent / unquote(value.split("#", 1)[0].split(' "', 1)[0].strip("<>"))
            if not safe_source_path(root, raw_target):
                continue
            target = raw_target.resolve()
            if not target.is_file():
                continue
            rel = target.relative_to(root).as_posix()
            if (not rel.startswith("docs/") or rel.startswith(ENGLISH_DOCS)
                    or rel in REPLACED_INDEXES or exclusion(PurePosixPath(rel))):
                continue
            if target not in selected:
                selected.add(target)
                if target.suffix == ".md":
                    pending.append(target)
    # Localizations never expand the source allowlist. Select only the exact
    # companion of an authored or explicitly generated file in this release.
    canonical = {p.relative_to(root).as_posix() for p in selected} | REPLACED_INDEXES
    for source in sorted(canonical):
        english = english_document(source) or LOCALIZED_DOCUMENT_ASSETS.get(source)
        if english:
            path = root / english
            if path.is_file() and safe_source_path(root, path):
                selected.add(path)

    # 배포본을 다시 선별할 때에는 이미 생략된 개발 스크립트가 디스크에 없다.
    # 이전 manifest의 해당 경로를 현재 정책으로 재검사해 단계 제외 사유를 유지한다.
    prior = root / "internal_release_manifest.json"
    if prior.exists():
        if not safe_source_path(root, prior):
            raise ValueError("prior_manifest_outside_source")
        previous = json.loads(prior.read_text(encoding="utf-8"))
        rows = previous.get("excluded", [])
        if not isinstance(rows, list):
            raise ValueError("invalid_prior_exclusions")
        recorded = {row["path"] for row in excluded}
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("path"), str):
                raise ValueError("invalid_prior_exclusion_path")
            name = row["path"]
            relative = PurePosixPath(name)
            if (relative.is_absolute() or ".." in relative.parts
                    or relative.as_posix() + ("/" if name.endswith("/") else "") != name):
                raise ValueError("unsafe_prior_exclusion_path")
            if not name.startswith(("scripts/common/", "scripts/tsg/", "scripts/capability/")):
                continue
            reason = exclusion(relative, directory=name.endswith("/"))
            if reason and name not in recorded and not (root / relative).exists():
                excluded.append({"path": name, "reason": reason,
                                 "origin": "prior_manifest_policy_recheck"})
                recorded.add(name)
    return sorted(selected), sorted(excluded, key=lambda x: x["path"])


def safe_source_path(root: Path, path: Path) -> bool:
    """파일뿐 아니라 중간 디렉토리의 symlink 이탈도 검사한다."""
    if not path.resolve().is_relative_to(root):
        return False
    for p in (path, *path.parents):
        if p == root:
            return True
        if p.is_symlink():
            return False
    return False


def sensitive_findings(path: Path, text: str) -> list[dict]:
    """높은 신호의 비밀·이메일·개인 경로만 검사하며 내용은 반환하지 않는다."""
    hits = []
    for line, content in enumerate(text.splitlines(), 1):
        for kind, pattern in SENSITIVE_PATTERNS.items():
            matches = list(pattern.finditer(content))
            if matches:
                hits.append({"line": line, "kind": kind})
    if path.suffix == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return hits
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            value = node.value
            if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            if any(re.search(r"(?:password|api_?key|access_?token|secret)$", n, re.I) for n in names):
                v = value.value.strip()
                if v and v.lower() not in {"password", "token", "secret", "none", "changeme"} and not any(c in v for c in "<>{}"):
                    hits.append({"line": node.lineno, "kind": "literal_credential"})
    return hits


def literal_path(node: ast.AST, known: dict[str, Path], source: Path) -> Path | None:
    """루트/자기 위치에 상대 조립한 상수 경로만 계산하고 코드는 실행하지 않는다."""
    if isinstance(node, ast.Name):
        return source if node.id == "__file__" else known.get(node.id)
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and "\n" not in node.value:
        return Path(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, right = literal_path(node.left, known, source), literal_path(node.right, known, source)
        return left / right if left is not None and right is not None else None
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id == "next" and node.args and isinstance(node.args[0], ast.GeneratorExp):
            # Repository discovery idiom: next(parent for parent in
            # Path(__file__).resolve().parents if (parent / '.git').exists()).
            expr = node.args[0]
            has_marker = any(isinstance(n, ast.Constant) and n.value == ".git" for n in ast.walk(expr))
            has_file = any(isinstance(n, ast.Name) and n.id == "__file__" for n in ast.walk(expr))
            if has_marker and has_file:
                return known.get("PROJECT_ROOT")
        if isinstance(node.func, ast.Name) and node.func.id in {"Path", "str"} and node.args:
            return literal_path(node.args[0], known, source)
        if isinstance(node.func, ast.Attribute) and node.func.attr in {"resolve", "absolute"}:
            p = literal_path(node.func.value, known, source)
            return p.resolve() if p is not None and p.is_absolute() else p
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        p = literal_path(node.value, known, source)
        return p.parent if p is not None else None
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents":
        p = literal_path(node.value.value, known, source)
        if p is not None and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int):
            try:
                return p.parents[node.slice.value]
            except IndexError:
                return None
    return None


def requirement_imports(root: Path) -> set[str]:
    req = root / "scripts/common/bootstrap/requirements.txt"
    names = set()
    if req.is_file():
        for line in req.read_text().splitlines():
            m = re.match(r"\s*([A-Za-z0-9_.-]+)(?:\[|[<=>!~]|\s*$)", line)
            if m:
                names.add(m[1].lower().replace("_", "-"))
    return names


def optional_fixture_read(text: str, line: int) -> bool:
    """같은 경로의 exists()로 skipUnless를 적용한 테스트 읽기만 구분한다."""
    tree = ast.parse(text)
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not function.lineno <= line <= function.end_lineno:
            continue
        readers = {
            node.func.value.id for node in ast.walk(function)
            if isinstance(node, ast.Call) and node.lineno == line
            and isinstance(node.func, ast.Attribute) and node.func.attr in READ_METHODS
            and isinstance(node.func.value, ast.Name)
        }
        for decorator in function.decorator_list:
            if not (isinstance(decorator, ast.Call) and decorator.args
                    and isinstance(decorator.func, ast.Attribute)
                    and isinstance(decorator.func.value, ast.Name)
                    and decorator.func.value.id == "unittest"
                    and decorator.func.attr == "skipUnless"):
                continue
            condition = decorator.args[0]
            if (isinstance(condition, ast.Call) and not condition.args and not condition.keywords
                    and isinstance(condition.func, ast.Attribute) and condition.func.attr == "exists"
                    and isinstance(condition.func.value, ast.Name)
                    and condition.func.value.id in readers):
                return True
    return False


def dependency_diagnostics(root: Path, paths: list[Path], source_text: dict[Path, str]) -> tuple[list[dict], dict]:
    """정적 의존과 동적 미해결을 구분한다. 유효성은 설치 완료를 뜻하지 않는다."""
    included = set(paths)
    by_module: dict[str, list[Path]] = defaultdict(list)
    for p in paths:
        if p.suffix == ".py":
            by_module[p.stem].append(p)
            if p.name == "__init__.py":
                by_module[p.parent.name].append(p)
    requirements = requirement_imports(root)
    diagnostics: list[dict] = []
    counts: Counter = Counter()
    edges: set[tuple[str, str, str]] = set()
    seen: set[tuple] = set()
    system_bridges: dict[str, dict] = {}

    def report(path: Path, line: int, kind: str, dependency: str = "", severity: str = "error") -> None:
        key = (path.relative_to(root).as_posix(), line, kind, dependency)
        if key in seen:
            return
        seen.add(key)
        row = {"path": key[0], "line": line, "kind": kind, "severity": severity}
        if dependency:
            row["dependency"] = dependency
        diagnostics.append(row)

    def require(path: Path, line: int, target: Path, kind: str) -> None:
        if not target.is_absolute():
            target = root / target
        if (kind == "static_reads"
                and target.as_posix() in {
                    "scripts/tsg/RAN/formal/common/cr_hybrid_search.py":
                        {"/proc/self/cgroup", "/proc/meminfo"},
                    "scripts/tsg/RAN/formal/common/test_entity_loader_lifecycle.py":
                        {"/proc/meminfo", "/proc/pressure/memory"},
                }.get(path.relative_to(root).as_posix(), ())):
            counts["runtime_host_metadata"] += 1
            edges.add((path.relative_to(root).as_posix(), target.as_posix(), "runtime_host_metadata"))
            return
        target = target.resolve()
        try:
            rel = target.relative_to(root).as_posix()
        except ValueError:
            report(path, line, "outside_source_dependency")
            return
        generated = (any(rel == p.rstrip("/") or rel.startswith(p) for p in GENERATED_ROOTS)
                or rel in LOCAL_REVIEW_OUTPUTS
                or rel in {".env", ".env.local"} or "/cases/" in rel or rel.endswith("/cases")
                or any(p in {"data", "logs", "vectordb", ".venv"} for p in Path(rel).parts)
                or Path(rel).name in {"incremental_state.json", "cr_domain_index.json", "section_domain_mapping.json", *GENERATED_DOMAIN_CONFIGS}
                or (rel.startswith("docs/common/baselines/") and rel.endswith(".json"))
                or Path(rel).name.endswith("_measured_results.md"))
        if generated:
            counts["generated_inputs"] += 1
            edges.add((path.relative_to(root).as_posix(), rel, "generated_input"))
            if rel.startswith("docs/common/baselines/") or Path(rel).name.endswith("_measured_results.md"):
                report(path, line, "fresh_measurement_required", rel, severity="review")
        elif target in included or rel in REPLACED_INDEXES:
            counts[kind] += 1
            edges.add((path.relative_to(root).as_posix(), rel, kind))
        elif target.is_dir() and any(p.is_relative_to(target) for p in included):
            counts[kind] += 1
        else:
            if path.name.startswith("test_") and Path(rel).name == "rule33_replay_source_ledger.json":
                optional = optional_fixture_read(source_text[path], line)
                report(path, line, "historical_test_fixture_optional" if optional else
                       "historical_test_fixture_required", rel, severity="review")
            elif kind == "literal_dependencies":
                report(path, line, "unverified_path_literal", rel, severity="review")
            elif kind == "document_links" and (exclusion(PurePosixPath(rel)) or target.exists()):
                report(path, line, "excluded_document_reference", rel, severity="review")
            else:
                report(path, line, "excluded_dependency" if target.exists() else "missing_dependency", rel)

    def module(path: Path, line: int, name: str, optional: bool = False, base: Path | None = None,
               search_dirs: list[Path] | None = None) -> None:
        top = name.split(".")[0]
        if top in sys.stdlib_module_names or top == "__future__":
            counts["stdlib_imports"] += 1
            return
        bridge = system_python_bridge(path, name, root) if base is None else None
        if bridge:
            relative = path.relative_to(root).as_posix()
            counts["declared_system_imports"] += 1
            system_bridges[relative] = bridge
            edges.add((relative, bridge["interpreter"] + ":" + name, "system_python_bridge"))
            return
        candidates = []
        namespace_dirs = []
        locations = [base] if base else [path.parent, *(search_dirs or []), root]
        parts = name.split(".")
        concrete_parent = False
        # Resolve each parent without importing its code. A concrete parent
        # package owns its __path__; an earlier namespace portion cannot supply
        # children behind it. PathFinder also preserves concrete-package
        # precedence across all search locations.
        from importlib.machinery import PathFinder
        for index, part in enumerate(parts):
            # A leaf name avoids importing/registering parent modules merely to
            # construct a namespace path. Explicit locations carry the parent.
            spec = PathFinder.find_spec(part, [str(p) for p in locations])
            if spec is None:
                if index and concrete_parent:
                    if not optional:
                        report(path, line, "unresolved_import", name)
                    return
                break
            if index < len(parts) - 1 and spec.submodule_search_locations is None:
                if not optional:
                    report(path, line, "unresolved_import", name)
                return
            if index < len(parts) - 1:
                if spec.origin:
                    require(path, line, Path(spec.origin), "local_imports")
                    concrete_parent = True
                locations = [Path(p) for p in spec.submodule_search_locations]
            elif spec.origin:
                candidates = [Path(spec.origin)]
            else:
                namespace_dirs = [Path(p) for p in spec.submodule_search_locations
                    if any(child.suffix == ".py" and child.is_relative_to(Path(p)) for child in included)]
        # Only selected Python descendants satisfy a delivered namespace.
        if namespace_dirs:
            for namespace in sorted(set(namespace_dirs)):
                require(path, line, namespace, "local_imports")
            return
        if not candidates:
            parts = tuple(name.split("."))
            for p in by_module.get(parts[-1], []):
                module_parts = p.with_suffix("").parts if p.name != "__init__.py" else p.parent.parts
                if len(parts) == 1 or module_parts[-len(parts):] == parts:
                    candidates.append(p)
            if candidates:
                report(path, line, "inferred_import_search_path", name, severity="review")
        if candidates:
            candidates = sorted(set(candidates))
            proximity = lambda p: len(os.path.commonpath([path.parent, p.parent]).split(os.sep))
            best = max(map(proximity, candidates))
            nearest = [p for p in candidates if proximity(p) == best]
            for p in nearest:
                require(path, line, p, "local_imports")
            if len(nearest) > 1:
                report(path, line, "ambiguous_import", name, severity="review")
            return
        if optional:
            return
        distribution = IMPORT_TO_DIST.get(top, top).lower().replace("_", "-")
        if distribution in requirements:
            counts["declared_external_imports"] += 1
        else:
            report(path, line, "unresolved_import", name)

    for path in paths:
        text = source_text[path]
        if path.suffix == ".py":
            try:
                tree = ast.parse(text)
            except SyntaxError as e:
                report(path, e.lineno or 0, "python_syntax_error")
                continue
            known = {n: root for n in ("PROJECT_ROOT", "ROOT", "_ROOT", "REPO_ROOT")}
            known.update({"HERE": path.parent, "SCRIPT_DIR": path.parent})
            # Function-local names do not overwrite module-level path declarations.
            for n in tree.body:
                if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value:
                    p = literal_path(n.value, known, path)
                    for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                        if p is not None and isinstance(t, ast.Name):
                            known[t.id] = p
            search_dirs = []
            subprocess_modules = {"subprocess"}
            subprocess_functions = set()
            for n in ast.walk(tree):
                if isinstance(n, ast.Import):
                    subprocess_modules.update(a.asname or a.name for a in n.names if a.name == "subprocess")
                elif isinstance(n, ast.ImportFrom) and n.module == "subprocess":
                    subprocess_functions.update(a.asname or a.name for a in n.names)
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Attribute) or n.func.attr not in {"insert", "append"}:
                    continue
                if ast.unparse(n.func.value) != "sys.path":
                    continue
                arg = n.args[1] if n.func.attr == "insert" and len(n.args) > 1 else n.args[0] if n.args else None
                p = literal_path(arg, known, path) if arg is not None else None
                if p is not None and p.is_absolute() and p.is_relative_to(root):
                    search_dirs.insert(0, p)
            for n in ast.walk(tree):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        module(path, n.lineno, a.name, search_dirs=search_dirs)
                elif isinstance(n, ast.ImportFrom):
                    base = path.parent
                    if n.level:
                        for _ in range(n.level - 1):
                            base = base.parent
                    if n.module:
                        module(path, n.lineno, n.module, base=base if n.level else None, search_dirs=search_dirs)
                    for a in n.names:
                        if a.name != "*":
                            name = f"{n.module}.{a.name}" if n.module else a.name
                            module(path, n.lineno, name, optional=True, base=base if n.level else None, search_dirs=search_dirs)
                elif isinstance(n, ast.Call):
                    fname = n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else ""
                    if fname in {"import_module", "spec_from_file_location"}:
                        arg = n.args[0] if fname == "import_module" and n.args else n.args[1] if len(n.args) > 1 else None
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and fname == "import_module":
                            module(path, n.lineno, arg.value, search_dirs=search_dirs)
                        elif arg is not None:
                            p = literal_path(arg, known, path)
                            if p is not None:
                                require(path, n.lineno, p, "dynamic_module_files")
                            else:
                                report(path, n.lineno, "dynamic_import", severity="review")
                    is_subprocess = ((isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id in subprocess_modules)
                                     or (isinstance(n.func, ast.Name) and n.func.id in subprocess_functions))
                    if is_subprocess and fname in {"run", "Popen", "call", "check_call", "check_output"} and n.args:
                        # Only actual command argument expressions establish command-file edges.
                        command = n.args[0]
                        args = command.elts if isinstance(command, (ast.List, ast.Tuple)) else [command]
                        dynamic = not isinstance(command, (ast.List, ast.Tuple, ast.Constant))
                        for arg in args:
                            p = literal_path(arg, known, path)
                            if p is None:
                                dynamic = True
                            if p is None or p.suffix not in {".py", ".sh"} or any(c in str(p) for c in "*?{}\n \t"):
                                continue
                            if not p.is_absolute():
                                p = (path.parent / p) if (path.parent / p).is_file() else root / p
                            require(path, n.lineno, p, "command_files")
                        if dynamic:
                            report(path, n.lineno, "dynamic_command", severity="review")
                    if fname in READ_METHODS:
                        is_builtin_open = isinstance(n.func, ast.Name) and fname == "open"
                        arg = n.args[0] if is_builtin_open and n.args else n.func.value if isinstance(n.func, ast.Attribute) else None
                        mode_node = n.args[1] if is_builtin_open and len(n.args) > 1 else n.args[0] if fname == "open" and n.args else None
                        modes = [mode_node] + [k.value for k in n.keywords if k.arg == "mode"]
                        if any(isinstance(m, ast.Constant) and isinstance(m.value, str) and any(x in m.value for x in "wax+") for m in modes if m is not None):
                            continue
                        p = literal_path(arg, known, path) if arg is not None else None
                        if p is not None:
                            require(path, n.lineno, p, "static_reads")
                        else:
                            report(path, n.lineno, "dynamic_read", severity="review")
            # String literals catch subprocess script names and ROOT / 'scripts/...' joins.
            docstrings = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
            for n in ast.walk(tree) if not path.name.startswith("test_") else ():
                if not isinstance(n, ast.Constant) or not isinstance(n.value, str) or id(n) in docstrings:
                    continue
                value = n.value
                if REPO_LITERAL.fullmatch(value) and not any(c in value for c in "{}*?<>| \t"):
                    require(path, n.lineno, root / value, "literal_dependencies")
        elif path.suffix == ".sh":
            for line, content in enumerate(text.splitlines(), 1):
                if content.lstrip().startswith("#"):
                    continue
                for value in REPO_TEXT_PATH.findall(content):
                    target = root / value
                    if not target.exists():
                        target = next((p / value for p in path.parents if p.is_relative_to(root) and (p / value).is_file()), target)
                    require(path, line, target, "shell_files")
        elif path.suffix == ".md":
            fence = False
            for line, content in enumerate(text.splitlines(), 1):
                if content.lstrip().startswith("```"):
                    fence = not fence
                if fence:
                    continue
                for value in MARKDOWN_LINK.findall(content):
                    if value.startswith(("http:", "https:", "mailto:", "#")):
                        continue
                    value = unquote(value.split("#", 1)[0].split(' "', 1)[0].strip("<>"))
                    if value and not any(c in value for c in "{}<>"):
                        require(path, line, path.parent / value, "document_links")
    diagnostics.sort(key=lambda d: (d["path"], d["line"], d["kind"], d.get("dependency", "")))
    return diagnostics, {"checked": dict(counts),
                         "system_python_bridges": [{"source": p, **bridge} for p, bridge in sorted(system_bridges.items())],
                         "edges": [{"source": s, "target": t, "kind": k} for s, t, k in sorted(edges)]}


def authored_cq_bindings(root: Path) -> dict[str, str]:
    """Validate present authored CQ components before creating a release artifact.

    The trusted sibling validates definition semantics and provenance; code from
    the inspected repository is never imported. Small sources without any CQ
    component have no bindings. Partial installations must satisfy the contract.
    """
    relative = Path("scripts/common/bootstrap/seeds/formal-cq")
    components = (root / relative, root / "scripts/common/bootstrap/materialize_formal_cq.py")
    stages = root / "scripts/common/bootstrap/stages.yaml"
    applicable = any(p.exists() or p.is_symlink() for p in components)
    if not applicable and stages.is_file():
        applicable = "materialize_formal_cq.py" in stages.read_text(encoding="utf-8")
    if not applicable:
        return {}
    import materialize_formal_cq as cq
    try:
        index_path = cq.safe_path(root, cq.INDEX)
        before = index_path.read_bytes()
        _, loaded = cq.catalog(root)
        if index_path.read_bytes() != before:
            raise ValueError("formal_cq_index_changed_during_validation")
        return {cq.INDEX.as_posix(): hashlib.sha256(before).hexdigest(),
                **{name: hashlib.sha256(raw).hexdigest() for name, (_, raw) in loaded.items()}}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("invalid_formal_cq_contract") from exc


def require_cq_bindings(bindings: dict[str, str], records: list[dict]) -> None:
    """Keep every validated CQ byte binding in the selected artifact."""
    selected = {row["path"]: row["sha256"] for row in records}
    if any(selected.get(name) != digest for name, digest in bindings.items()):
        raise ValueError("formal_cq_binding_missing_or_changed")


def validate_document_asset_source(data: bytes) -> None:
    """검토한 그림 SVG는 자체 도형·텍스트와 내부 ID 참조만 사용한다."""
    if len(data) > 2 * 1024 * 1024 or re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", data, re.I):
        raise ValueError("invalid_document_asset_source")
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, UnicodeDecodeError) as exc:
        raise ValueError("invalid_document_asset_source") from exc
    namespace = "{http://www.w3.org/2000/svg}"
    allowed = {"svg", "g", "defs", "marker", "path", "rect", "text", "tspan", "line",
               "title", "desc", "circle", "ellipse", "polyline", "polygon"}
    allowed_tags = {namespace + tag for tag in allowed}
    if root.tag != namespace + "svg":
        raise ValueError("invalid_document_asset_source")
    for node in root.iter():
        if node.tag not in allowed_tags:
            raise ValueError("invalid_document_asset_source")
        for key, value in node.attrib.items():
            attribute = key.rsplit("}", 1)[-1].lower()
            if attribute.startswith("on") or attribute in {"href", "src", "style"}:
                raise ValueError("invalid_document_asset_source")
            if "url" in value.lower() and not re.fullmatch(r"url\(#[A-Za-z_][\w.-]*\)", value):
                raise ValueError("invalid_document_asset_source")


def inventory(root: Path) -> dict:
    cq_bindings = authored_cq_bindings(root)
    paths, excluded = discover(root)
    source_text = {}
    source_bytes = {}
    sensitivity = []
    selected = []
    for p in paths:
        data = p.read_bytes()
        if p.relative_to(root).as_posix() in DOCUMENT_ASSETS:
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("invalid_document_asset")
            selected.append(p)
            source_text[p] = ""
            source_bytes[p] = data
            continue
        if p.relative_to(root).as_posix() in DOCUMENT_ASSET_SOURCES:
            validate_document_asset_source(data)
        text = data.decode("utf-8", errors="replace")
        hits = sensitive_findings(p, text)
        if hits:
            sensitivity.extend({"path": p.relative_to(root).as_posix(), **h, "severity": "review", "selection": "withheld"} for h in hits)
            excluded.append({"path": p.relative_to(root).as_posix(), "reason": "sensitive_content_candidate"})
        else:
            selected.append(p)
            source_text[p] = text
            source_bytes[p] = data
    diagnostics, dependencies = dependency_diagnostics(root, selected, source_text)
    diagnostics.extend({**h, "kind": "sensitive_" + h["kind"]} for h in sensitivity)
    try:
        result = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
        tracked = {p.decode() for p in result.stdout.split(b"\0") if p}
    except (OSError, subprocess.CalledProcessError):
        tracked = set()
    files = []
    for p in selected:
        # Export checks this exact revision again. A concurrent edit after the
        # privacy/dependency scan cannot become an unchecked manifest binding.
        data = source_bytes[p]
        rel = p.relative_to(root).as_posix()
        files.append({"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "in_source_index": rel in tracked})
    require_cq_bindings(cq_bindings, files)
    return {
        "state": "source_candidate_plan", "measured_at": datetime.now(timezone.utc).isoformat(),
        "policy": {"roots": SOURCE_ROOTS, "root_files": ROOT_FILES, "excluded_parts": sorted(EXCLUDED_PARTS),
                   "document_entrypoints": DOC_SEEDS, "document_roots": DOC_PREFIXES,
                   "excluded_names": sorted(EXCLUDED_NAMES), "excluded_prefixes": EXCLUDED_PREFIXES,
                   "exact_development_exclusions": EXCLUDED_DEPLOYMENT_FILES,
                   "local_review_outputs": sorted(LOCAL_REVIEW_OUTPUTS),
                   "source_data_roots": GENERATED_ROOTS, "symlinks": "excluded", "git_history": "excluded"},
        "files": files, "excluded": sorted(excluded, key=lambda x: x["path"]),
        "authored_cq_bindings": cq_bindings,
        "diagnostics": diagnostics, "dependencies": dependencies,
        "verification_scope": ["working-tree discovery including untracked files", "sensitive-pattern withholding with redacted diagnostics", "static imports, read paths, command literals and document links", "all copied Python syntax"],
        "pending_acceptance": ["dynamic imports, commands and reads", "semantic PII review", "fresh download and build", "actual feature execution", "corporate Windows/WSL2 installation", "upload and external download"],
        "generated_domain_configs": {"withheld_names": sorted(GENERATED_DOMAIN_CONFIGS),
            "reason": "regenerated by domain-vocab 01/02/03/04 --fresh/05/08 from selected upstream inputs",
            "curated_bases": ["ontology/config/domain_synonyms_base.json",
                              "ontology/config/tsg/RAN/formal/RAN{1..5}/domain_synonyms_base.json"]},
        "withheld_test_fixtures": [{"path": "scripts/capability/answer/answer_pipeline/testdata/rule33_replay_source_ledger.json",
            "consumer": "scripts/capability/answer/answer_pipeline/test_audit_gates.py",
            "reason": "private historical replay is optional; portable synthetic regression runs without this fixture"}],
    }


def summary(report: dict) -> dict:
    return {"state": report["state"], "files": len(report["files"]), "bytes": sum(f["bytes"] for f in report["files"]),
            "untracked_in_source": sum(not f["in_source_index"] for f in report["files"]),
            "excluded_entries": len(report["excluded"]),
            "diagnostics": dict(Counter(d["kind"] for d in report["diagnostics"])),
            "errors": sum(d["severity"] == "error" for d in report["diagnostics"]),
            "reviews": sum(d["severity"] == "review" for d in report["diagnostics"]),
            "required_followups": dict(Counter(d["kind"] for d in report["diagnostics"] if d["kind"] in {
                "fresh_measurement_required", "historical_test_fixture_required"})),
            "pending_acceptance": report["pending_acceptance"]}


# README와 에이전트 시작 안내의 첫 요청은 같은 범위 선택 계약을 사용한다.
FIRST_INSTRUCTION = """이 저장소의 docs/common/process/internal_agent_workflow.md를 읽고 내 작업을 진행해줘.
목표는 [규격 질의응답 / 기능 기획 / 회의 보고서 / 데이터 구축·갱신 / 새 분석 기능 개발]이고,
관심 주제는 [CA 등 주제명과 이 업무에서 뜻하는 대상]이야.
필요한 자료는 [회의 기고문·결정 / TS / CR / TR / 이메일]이고,
관심 범위는 [WG·회의·기간·규격·Release]야.
사용 환경은 [개인 PC / 서버]이고, 기존 서비스나 다른 사용자의 작업은 [있음 / 없음 / 모름]이야.
첫 결과는 [확인할 질문이나 보고서 한 건]이야.
이번 작업에 허용할 자원은 [RAM / 디스크 사용 증가량 / 실행 시간]이고, 모르는 값은 모름이야.
현재 환경의 메모리·디스크·CPU/GPU와 설치·데이터 상태를 확인하고 필요한 안내의 해당 절만 읽어줘.
이미 정한 사항은 활용하고, 빠진 선택지만 묶어서 확인해줘. WG는 관심 분야이며 전체 다운로드 요청이 아니야.
첫 설치라면 고정 TS·회의·TDoc·CR·TR·메일의 대표 입력으로 소량 검증하고 첫 질문을 연습해줘.
추가 업무 자료는 지원되는 가장 작은 구축 경로부터 제안하고, 받을 자료와 자원 한도를 확정한 뒤 진행해줘.
작은 범위가 지원되지 않으면 범위를 줄이거나 필요한 개발을 제안하고, 전체 WG 구축으로 대신하지 마.
새 구축은 별도 빈 DB 환경에서 진행하고 실제 실행 결과와 이어갈 위치를 남겨줘."""


def generated_files(report: dict) -> dict[str, str | bytes]:
    note_en = r"""# SPECTRA

**English** · [한국어](README.ko.md)

### From 3GPP documents to an engineering knowledge base

SPECTRA connects 3GPP specifications with the discussions and decisions behind
them. Build a knowledge graph and a vector index for the documents you need,
then use Claude Code or Codex to check the evidence behind an answer, plan a
feature, or trace what changed in a meeting or release.

SPECTRA is an internal project of **Samsung Electronics’ System LSI Business**.
The [spectra-ontology](https://github.com/spectra-ontology) organization owns this GitHub repository.
[@shychoi10](https://github.com/shychoi10), a Staff Engineer in Samsung Electronics’ System LSI Business, is the SPECTRA project owner and maintainer.
SPECTRA was developed with support from Samsung Electronics.

[Getting started](docs/en/common/process/internal_agent_workflow.md) ·
[Adoption guide](docs/en/common/process/internal_distribution_guide.md) ·
[Project overview](docs/en/common/process/internal_project_overview.md) ·
[Installation](docs/en/common/process/internal_install_guide.md) ·
[User manual](docs/en/common/process/internal_user_manual.md)

![Start with a question and a resource budget, verify the installation with a fixed sample, and build only the sources you need.](docs/common/process/assets/distribution-guide/first-use.en.svg)

## What you can do

| Use case | Example question | What to expect |
|---|---|---|
| **Standards Q&A** | When does a procedure apply, and what are its exceptions? | An answer that cites the specification, release, and clauses. |
| **Feature planning** | What does the UE or network need to implement? | Requirements and processing steps tied to the relevant source material. |
| **Meeting and technical analysis** | Which proposals led to a decision, and which specifications could it affect? | A meeting brief, decision trace, or change-impact report. |

## How it works

![Specifications, meeting records, and email feed relationship search in Neo4j and semantic search in Qdrant. The agent checks the sources behind an answer, plan, or analysis.](docs/common/process/assets/project-overview/standards-knowledge.en.svg)

Neo4j stores relationships among documents, meetings, specifications, and
releases. Qdrant finds relevant passages using local embeddings from
`BAAI/bge-m3` by default. The agent uses both to find and check sources
before writing. Git carries the code, schemas, configuration templates, and
agent skills. Each installation retrieves its own documents and model and builds
its own databases.

## Start here

Get the code from the [public SPECTRA repository](https://github.com/spectra-ontology/spectra).
For a company-managed Git copy, use the URL your deployment owner provides.

**Already passed the smoke test?** Open the [first question guide](docs/en/common/process/internal_agent_workflow.md#after-smoke)
or paste this into Claude Code or Codex.

> The smoke test passed. Check whether the current data can answer [my first question] and, if I need more sources, help me choose what to include in my database and set resource limits before building it.

| Where you run the installer | How to start |
|---|---|
| Personal PC | Use `--target pc`. A fresh installation defaults to CPU. Choose one specification release or one meeting for your first work database. |
| Allocated server | Run `--target server` in an isolated environment **on the server**. [Set the device, disk growth limit and available RAM floor](docs/en/common/process/internal_install_guide.md#installation-target) with the operator. |

1. **Pick a question and a machine.** The examples below use a personal PC.
   The [installation guide](docs/en/common/process/internal_install_guide.md#2-prepare-windows-and-ubuntu)
   covers Windows with WSL2 and Docker, as well as Ubuntu directly.
2. **Preview and verify a fixed sample.** From the repository root in Bash, run
   this preview to check the distribution and see the planned scope without
   writing files or making network requests.

   ```bash
   PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --smoke --profile cpu --preview
   ```

   Follow the [smoke test procedure](docs/en/common/process/internal_install_guide.md#51-verify-a-small-build-with-representative-data)
   to run it against a fresh database environment. The fixed sample includes a
   TS, meeting material, a TDoc, a CR, a TR, and email. In `result.json`, look
   for a top-level `PASS`, which includes the final integration check.

   For your first question, use `source_only_work_root` from `result.json` and
   the matching DB configuration. Follow the
   [smoke handoff commands](docs/en/common/process/internal_install_guide.md#51-verify-a-small-build-with-representative-data)
   to set the working directory and use the original installation's Python path.

3. **Build only what your question needs.** A bounded build gives you a working
   graph and vector index. In a [CPU test](docs/en/common/process/internal_deployment_readiness.md#bounded-cpu-example),
   a single TS 38.201 Release 18 produced 28 graph sections and 21 vector chunks.
   Measure disk use, RAM and time on your own selection before expanding it.

For a bounded build, `--preview` checks your scope and resource settings. `--plan`
prepares the virtual environment, packages, and initial inputs. It writes files
and uses the network. Follow the [build procedure](docs/en/common/process/internal_install_guide.md#52-select-the-data-for-your-work) for the execution command.

Open the repository root in Claude Code or Codex and use the
[agent workflow](docs/en/common/process/internal_agent_workflow.md#your-first-instruction).

Your current IDE agent can lead installation, builds, and first use. A separate
approved agent CLI is an option for automated delegation. The user or operator
runs commands that require `sudo`.

<details>
<summary>Copy a first request for your agent</summary>

Replace the bracketed text with what you know. Leave other choices as unknown.

```text
Read docs/en/common/process/internal_agent_workflow.md in this repository and carry out my task.
My goal is [standards Q&A / feature planning / meeting report / data build and update / development of a new analysis feature],
and my topic of interest is [a topic such as CA and what it means in this task].
I need [meeting contributions and decisions / TS / CR / TR / email],
within [WG, meetings, period, specifications, and Release].
My environment is [personal PC / server], and existing services or other users' work are [present / absent / unknown].
The first result is [one question to check or one report].
The resources allowed for this task are [RAM / disk usage growth / execution time]; unknown values are unknown.
Check the current memory, disk, CPU/GPU, installation, and data state, and read only the relevant sections of the necessary guides.
Reuse decisions already made and ask about missing choices together. The WG identifies my area of interest; it is not a request to download the whole WG.
For a first installation, run a small validation with the fixed representative TS, meeting, TDoc, CR, TR, and email inputs, then practice the first question.
For additional work materials, propose the smallest supported build path first, and proceed after the materials and resource limits are settled.
If a small scope is unsupported, propose a narrower scope or the required development rather than substituting a whole-WG build.
Use a separate empty DB environment for a new build, and record actual execution results and where to resume.
```

</details>

## Choose your sources

The operational scope centers on RAN1–RAN5, their meeting and email material,
and TSG_RAN technical reports. Your local evidence covers the sources you
actually selected, downloaded, and indexed.

| If you need… | Start with… |
|---|---|
| A specification or technical report | One release per TS or TR. Use `--document` to combine specific documents and releases. |
| Contributions presented at a meeting | One exact TDoc meeting folder. A single folder can contain thousands of documents. |
| Meeting decisions | The final meeting report and its official listing, rather than all contribution files. |
| Change requests | A CR pack filtered by working group and release. |
| Mailing-list discussion | One or more explicit messages and their local graph and index. |

This preview selects just **RAN1 TS 38.214 Release 18**.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --preview --target pc --profile cpu --build-mode bounded --scope RAN1 \
  --data-kind TS --spec RAN1:38.214 --release 18 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

To analyze meeting contributions, this preview selects one exact meeting folder,
**RAN1 `TSGR1_121`**.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --preview --target pc --profile cpu --build-mode bounded --scope RAN1 \
  --data-kind tdoc --meeting RAN1:TSGR1_121 --min-company-tdocs 1 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

One meeting can contain thousands of contributions. For a first TDoc build,
[stop at the file list](docs/en/common/process/internal_install_guide.md#bounded-tdocs)
with `--until bounded.meetings.urls` and review the count before downloading the documents.
For decisions alone, [select the final report](docs/en/common/process/internal_install_guide.md#bounded-reports).

Set the example resource limits to suit your machine. `--min-memory-gb`
specifies how much RAM to leave available. See the
[examples by source type](docs/en/common/process/internal_install_guide.md#bounded-examples)
for electronic and bis meeting folders and the commands to prepare and run
a build. Bounded TDoc, meeting-report, CR, and email builds each run separately
in a fresh database environment. Pick an entire working group only after
checking the collection size and its budget.

## Extend it as your work grows

| To do this | Read next |
|---|---|
| Add a meeting to a completed bounded TDoc build | [Add a selected meeting](docs/en/common/process/internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build) |
| Refresh a full build with new meetings or releases | [Updates for meetings and specifications](docs/en/common/process/internal_update_guide.md) |
| Add an ontology property or relationship | [Ontology guide](docs/en/common/process/internal_ontology_guide.md) |
| Compare or switch local embedding models | [Embedding guide](docs/en/common/process/internal_embedding_guide.md) |
| Inspect tables, figures, and equations or design a new analysis | [User manual](docs/en/common/process/internal_user_manual.md) |

## Find a guide

| If you want to… | Start with… |
|---|---|
| Understand the architecture, use cases, and supported scope | [Project overview](docs/en/common/process/internal_project_overview.md) |
| Introduce SPECTRA to a team or choose between a personal PC and a server | [Adoption guide](docs/en/common/process/internal_distribution_guide.md) |
| Prepare WSL2 and Docker, run the small check, or choose a build | [Installation guide](docs/en/common/process/internal_install_guide.md) |
| Know what to ask your IDE agent and what to run yourself | [Getting started with your agent](docs/en/common/process/internal_agent_workflow.md) |
| Search sources, check citations, plan a feature, or generate a report | [User manual](docs/en/common/process/internal_user_manual.md) |
| Back up or restore local data and databases | [Backup guide](docs/en/common/process/internal_backup_guide.md) |

Browse the [English documentation index](docs/en/README.md) or switch to the
[Korean README](README.ko.md) for more examples. See [LICENSE](LICENSE) for
licensing and attribution.
"""
    # Older deployment sources have only Korean reference documents. Keep their
    # generated navigation valid. If a source supplies any translations, the
    # export checks that the complete set is present.
    has_english_docs = any(row["path"].startswith(ENGLISH_DOCS) for row in report["files"])
    if not has_english_docs:
        for english_id, korean_id in (
            ("2-prepare-windows-and-ubuntu", "2-windows와-ubuntu-준비"),
            ("51-verify-a-small-build-with-representative-data", "51-대표-자료로-소량-구축을-검증한다"),
            ("14-add-meetings-to-a-bounded-meeting-tdoc-build", "14-회의tdoc-선택-구축에-다음-회의를-추가하기"),
            ("your-first-instruction", "첫-지시"),
        ):
            note_en = note_en.replace("#" + english_id, "#" + korean_id)
        note_en = note_en.replace("English documentation index", "Korean documentation index")
        note_en = note_en.replace("project-overview/standards-knowledge.en.svg",
                                  "project-overview/standards-knowledge.png")
        note_en = note_en.replace("docs/en/", "docs/")
    note_ko = """# SPECTRA

[English](README.md) · **한국어**

### 표준 원문에서 나의 업무 지식 기반으로

3GPP 표준과 기술 논의를 연결하고, **원문 근거를 확인하며 답변·기획·분석에 활용하는 프로젝트**입니다.
필요한 공식 자료를 개인 PC나 할당받은 서버 환경에 내려받아 지식 그래프와 벡터 DB를 구축하고,
Claude Code 또는 Codex와 함께 업무 범위와 분석 방법을 발전시킬 수 있습니다.

SPECTRA는 **삼성전자 System LSI 사업부의 사내 프로젝트**입니다.
이 GitHub 저장소는 [spectra-ontology](https://github.com/spectra-ontology) 조직이 소유합니다.
SPECTRA의 프로젝트 소유자이자 관리자는 삼성전자 System LSI 사업부 소속 Staff Engineer인 [@shychoi10](https://github.com/shychoi10)입니다.
SPECTRA는 삼성전자의 지원을 받아 개발되었습니다.

**필요한 규격·Release나 회의 한두 개를 골라 작게 시작합니다.** 첫 질문과 사용할 자원을
기준으로 자료를 선택하고, 결과를 확인하며 다음 구축 범위를 정합니다.

**[처음 시작하기](docs/common/process/internal_agent_workflow.md)** ·
**[도입·활용 가이드](docs/common/process/internal_distribution_guide.md)** ·
**[프로젝트 소개](docs/common/process/internal_project_overview.md)** ·
**[설치 안내](docs/common/process/internal_install_guide.md)** ·
**[사용자 매뉴얼](docs/common/process/internal_user_manual.md)**

![업무 목적과 개인 PC·서버의 자원에 맞춰 자료를 선택하고, 작은 구축 결과를 확인하며 다음 범위를 정하는 과정](docs/common/process/assets/distribution-guide/first-use.png)

*첫 질문에 필요한 자료부터 구축하고, 결과를 확인하며 범위를 넓힙니다.*

## 어떤 일에 활용할 수 있나요?

하나의 기술을 이해하려면 규격의 동작 조건뿐 아니라 제안·결정의 경위, 관련 계층의 요구사항,
판본별 변경을 함께 살펴봐야 합니다. SPECTRA는 흩어진 자료를 연결하고,
검색한 원문에서 최종 결과까지 근거를 따라갈 수 있도록 합니다.

| 활용 예시 | 시작할 수 있는 질문 | 확인할 결과 |
|---|---|---|
| **표준 질의응답** | 이 동작은 언제 적용되며, 예외와 파라미터는 무엇인가? | 규격·판본·절을 인용한 답변과 검토 기록 |
| **기능 구현 기획** | 단말·망에서 무엇을 구현하고, 어떤 입력과 선행 조건을 확인해야 하는가? | 역할별 요구사항·처리 흐름과 주장별 근거 |
| **회의·기술 분석** | 어떤 제안이 논의·결정되었고, 관련 규격에 어떤 영향을 주는가? | 회의 분석·브리핑·변경 영향 등 유형별 보고서 |

이 세 가지는 **공통 지식 기반을 사용하는 활용 예시**입니다. 자신의 질문과 결과 형식에 맞게
입력 자료·온톨로지·검색·스킬을 조정하고 새로운 분석 기능을 더할 수 있습니다.

## 어떻게 연결되나요?

![공식 문서와 이메일을 로컬 지식 그래프·의미 검색으로 연결하고 승인 에이전트가 답변·기획·분석에 활용하는 구조](docs/common/process/assets/project-overview/standards-knowledge.png)

*원문에서 문서·절·판본과 관계를 보존하고, 같은 근거를 여러 업무에서 활용합니다.*

| 구성 | 담당하는 일 |
|---|---|
| **온톨로지와 Neo4j** | 항목의 종류·속성·관계를 정의하고, 문서·회의·규격·기술 요소 사이의 연결을 저장·조회합니다. |
| **로컬 임베딩과 Qdrant** | 원문 구간과 질문을 벡터로 바꾸고, 의미가 가까운 구간을 찾습니다. 기본 모델은 로컬 `BAAI/bge-m3`입니다. |
| **회사 승인 에이전트** | 관계 조회와 의미 검색으로 찾은 원문을 대조하고, 조건·예외·판본을 확인해 결과를 작성합니다. |
| **검사와 검토 기록** | 인용·원문·주장을 대조하고 감사·독립 검토·최종 본문 해시를 기록해 결과와 근거를 연결합니다. |

**Git으로 받는 것은 재구축 방법과 실행 소스입니다.** 코드·스키마·수동 설정·초기 수집 목록·
에이전트 지침·스킬·문서를 전달합니다. 공식 원문, 모델, 파싱 결과, DB, 개인 설정과 업무 결과는
각 PC에서 준비하고 관리합니다. 임베딩은 로컬에서 수행합니다. 판단과 작성에는 회사가 승인한
계정·모델을 사용하고, 에이전트에는 승인된 범위의 자료를 전달합니다.

이 구조에 연결할 자료와 수집 조건은 [자료·범위 선택](#어떤-자료와-범위를-선택하나요)에서 정합니다.

## 처음 받았다면 여기서 시작하세요

소스는 [SPECTRA 공개 저장소](https://github.com/spectra-ontology/spectra)에서 받습니다.
회사에서 별도 Git 저장소를 운영한다면 배포 담당자가 안내한 주소를 사용하세요.

**소량 검증을 마쳤다면** [첫 질문 안내](docs/common/process/internal_agent_workflow.md#after-smoke)를
따르거나 아래 문장에서 질문만 바꿔 Claude Code 또는 Codex에 입력하세요.

> 소량 검증을 마쳤어요. [첫 질문]에 지금 자료로 답할 수 있는지 확인하고, 자료가 더 필요하면 업무용 DB에 넣을 자료와 자원 한도를 저와 먼저 정해 주세요.

| 실행 위치 | 시작 방법 |
|---|---|
| 개인 PC | `--target pc`를 선택합니다. 새 설치의 기본값은 CPU입니다. 첫 업무용 DB는 규격 한 판본이나 회의 한 건으로 시작합니다. |
| 할당받은 서버 | **서버 안의 독립 환경**에서 `--target server`로 실행합니다. 운영자와 [장치·디스크 증가 한도·가용 RAM 하한](docs/common/process/internal_install_guide.md#installation-target)을 정합니다. |

1. **목표와 실행 환경을 정하고 소스를 받습니다.** 첫 질문이나 보고서 한 건을 정하고,
   [이번 작업에 쓸 자원](docs/common/process/internal_agent_workflow.md#resource-budget)을 확인합니다.
   아래 예시는 개인 PC 기준입니다. Windows + WSL2 Ubuntu + Docker와 Linux Ubuntu 직접 설치를
   안내합니다. [소스 받기](docs/common/process/internal_install_guide.md#3-전달-파일을-받고-저장소-루트로-이동)와
   [환경 준비](docs/common/process/internal_install_guide.md#2-windows와-ubuntu-준비)를 따르고,
   CPU/GPU에 맞는 설치 프로필을 고릅니다. `sudo`가 필요한 준비는 사용자 또는 운영자가 실행하고,
   에이전트는 명령 제시와 결과 확인을 맡습니다.

2. **대표 자료로 연결을 확인하고 첫 질문을 해봅니다.** 미리보기에서 설치기가 배포 파일을 자동 검사합니다.
   저장소 루트의 Bash에서 다음 명령을 실행합니다. 이 명령은 파일을 쓰거나 네트워크에 접속하지 않습니다.

   ```bash
   PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --smoke --profile cpu --preview
   ```

   [설치 안내 5.1절](docs/common/process/internal_install_guide.md#51-대표-자료로-소량-구축을-검증한다)의
   고정 TS·회의 목록·TDoc·최종 회의록·CR·TR·메일을 소량 수신해 파싱·Neo4j·로컬 임베딩·Qdrant·검색과 갱신을
   확인합니다. [Phase-1~11의 대표 검증 범위](docs/common/process/internal_install_guide.md#smoke-phase-coverage)와
   `result.json`의 단계별 검사 결과·추가 검토 항목을 확인한 뒤,
   [사용자 매뉴얼 2~6절](docs/common/process/internal_user_manual.md#2-설치-환경과-구축-범위-확인)로 첫 질문을 연습합니다.

   첫 질문은 `result.json`의 `source_only_work_root`에서 이어갑니다.
   검증 DB에 맞는 `.env`와 최초 설치 가상환경의 `PY`를 사용하는 전환 절차는
   [설치 안내 5.1절](docs/common/process/internal_install_guide.md#51-대표-자료로-소량-구축을-검증한다)에 있습니다.

3. **질문에 필요한 자료만으로 업무용 DB를 만듭니다.** [CPU 검증 사례](docs/common/process/internal_deployment_readiness.md#bounded-cpu-example)에서는
   TS 38.201 Release 18 한 건으로 그래프에 절 28개, 벡터 DB에 청크 21개를 적재했습니다.
   자신의 범위로 디스크 사용량·RAM·처리 시간을 확인하고,
   추가 자료는 아래 [자료·범위 선택](#어떤-자료와-범위를-선택하나요)에서 고릅니다. RAN1~5의
   TS/TR 규격·Release, 회의의 TDoc·최종 회의록, CR 팩 또는 메일 메시지 중 필요한 자료와 자원 한도를 정한 뒤
   **별도 빈 DB 환경에 최초 구축**합니다. 결과를 확인하며 다음 자료와 자신의 분석 기능을 계획합니다.
   전체 WG 구축은 실제 수집량과 자원을 확인한 뒤 별도로 선택합니다.

   회의 업무는 [기고문 본문](docs/common/process/internal_install_guide.md#bounded-tdocs)과
   [최종 회의록의 결정](docs/common/process/internal_install_guide.md#bounded-reports) 중 필요한 경로를 고릅니다.
   TDoc 구축을 완료한 뒤 다음 회의는 [전용 추가 실행기](docs/common/process/internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기)로 이어갑니다.

설치 전 `--preview`로 선택 범위·현재 자원을 조회합니다. `--plan`은 가상환경·패키지·초기 입력을
준비하며 다운로드와 파일 쓰기를 수행합니다. 실제 명령은 [설치 안내 5.2~7절](docs/common/process/internal_install_guide.md#52-실제-업무용-구축-범위를-선택한다)을 따릅니다.

> **적재와 임베딩은 자원을 확인하며 순차 실행합니다.** 호스트와 Docker의 메모리를 함께 확인하고,
> 현재 단계에 필요한 서비스만 기동합니다. 소량 검증과 최초 구축은 설치 안내의 빈 DB·포트 조건을
> 따르며, 기존 구축본을 조회할 때는 확인한 서비스를 재사용합니다.
> [공통 실행 지침 §1.3](AGENTS.md#1-환경과-호출)에 자원 확인·정지·볼륨 보존 규칙이 있습니다.

Claude Code 또는 Codex로 저장소 루트를 열고,
[에이전트에게 첫 지시 전달하기](docs/common/process/internal_agent_workflow.md#첫-지시)를 따라 진행합니다.
현재 대화의 에이전트가 로컬 설치·구축 명령과 검색·판단·작성·검토를 진행합니다.
보고서와 단계별 판단은 작업팩의 입력·결과 파일로 이어가며, 별도 CLI는 자동 위임을 선택할 때 연결합니다.
목적·첫 결과·알고 있는 자료 범위를 알려주면 됩니다. 모르는 항목은 `모름`으로 남기면
에이전트가 환경과 지원 범위를 확인하고, 수집 전에 필요한 선택을 함께 정합니다.

<details>
<summary><strong>에이전트에 전달할 첫 요청 양식</strong></summary>

아래 요청의 대괄호를 자신의 업무에 맞게 바꿔 전달하세요.

```text
__SPECTRA_FIRST_INSTRUCTION__
```

</details>

## 어떤 자료와 범위를 선택하나요?

현재 중심 범위는 **RAN1~RAN5의 공식 문서·이메일·도메인 어휘**, 그리고 **TSG_RAN의 TR**입니다.
공식 자료는 기고문(TDoc), 최종 회의록의 결정, 기술 규격(TS), 변경 요청(CR), 기술 보고서(TR)를
포함합니다. 이메일은 메시지·스레드·문서 연결과 로컬 벡터 검색으로 활용합니다.
개발 환경의 자료 종류별 구축 기록은 프로젝트 소개에서 확인하며, 자신의 실제 근거 범위는
해당 PC에서 받은 자료와 적재 결과로 확인합니다.

**워킹그룹(WG)은 관심 분야를 정하는 선택입니다.** 실제 다운로드는 첫 질문에 필요한 자료 유형과
규격·Release 또는 회의 범위, 디스크 사용 한도를 정한 뒤 시작합니다.

| 시작 방법 | 구축 범위 | 다음 자료 반영 |
|---|---|---|
| **고정 소량 검증** `--smoke` | 정해진 TS·회의 목록·TDoc·최종 회의록·CR·TR·메일 대표 입력 | 추가 업무 자료는 별도 구축 |
| **TS/TR 선택** `--build-mode bounded` | RAN1~5의 지정한 규격·Release. 여러 WG의 TS·TR을 함께 선택 가능 | 새 규격·Release는 새로 받은 소스와 별도 데이터·DB 환경에 구축 |
| **회의 TDoc 선택** `--build-mode bounded` | RAN1~5의 선택 회의 폴더에 있는 기고문 본문 전체. 최소 단위는 회의 폴더 | 완료한 환경에 전용 실행기로 회의 추가 |
| **최종 회의록 선택** `--build-mode bounded` | 선택 회의의 공식 목록 메타데이터·최종 회의록 결정과 벡터 | 추가 회의는 별도 데이터·DB 환경에 구축 |
| **CR 팩 선택** `--build-mode bounded` | 공식 팩에서 지정 WG·Release의 CR 문서·본문과 벡터 | 추가 팩은 별도 데이터·DB 환경에 구축 |
| **메일 메시지 선택** `--build-mode bounded` | 지정 메시지의 메타데이터·독립 메일 그래프·본문 벡터 | 추가 메시지는 별도 데이터·DB 환경에 구축 |
| **WG 전체 구축** `--build-mode full` | 회의·TDoc는 회의 조건을 적용하고, TS·TR·CR·메일은 선택 WG에 설정된 전체 수집 범위 사용 | Phase-10 회의 갱신·Phase-11 TS·CR·TR 갱신 |

처음 업무 자료를 구축할 때는 [설치 안내의 목적별 예시](docs/common/process/internal_install_guide.md#bounded-examples)에서
한 가지를 고릅니다. 규격 질의응답은 TS 한 규격·Release, TR 분석은 TR 한 규격·Release,
회의 분석은 정확한 회의 폴더 한 개, 이메일 분석은 메시지 한 개부터 계획할 수 있습니다.
회의 결정만 필요하면 최종 회의록을 선택합니다. CR은 공식 팩 안의 대상 WG·Release와 문서 수를 확인합니다.

다음 두 미리보기 중 목적에 맞는 한 가지를 고릅니다. Ubuntu/Linux의 Bash에서 업무용으로
받은 소스의 저장소 루트로 이동한 뒤 실행합니다. **규격 질의응답**은 RAN1의 TS 38.214,
Release 18 한 규격을 선택하는 예시입니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \\
  --preview --target pc --profile cpu --build-mode bounded --scope RAN1 \\
  --data-kind TS --spec RAN1:38.214 --release 18 \\
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

**회의 기고문 분석**은 RAN1의 `TSGR1_121` 폴더 한 개를 선택하는 예시입니다.
해당 폴더의 기고문 본문 전체를 처리하므로 한 회의에도 수천 건이 있을 수 있습니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \\
  --preview --target pc --profile cpu --build-mode bounded --scope RAN1 \\
  --data-kind tdoc --meeting RAN1:TSGR1_121 --min-company-tdocs 1 \\
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

첫 기고문 구축은 [목록 확인 절차](docs/common/process/internal_install_guide.md#bounded-tdocs)에 따라
`--until bounded.meetings.urls`로 파일 목록까지만 실행합니다. 건수와 디스크 여유를 확인한 뒤 본문을 받습니다.
**회의 결정만 확인**하려면 [최종 회의록 선택 예시](docs/common/process/internal_install_guide.md#bounded-reports)의
`--data-kind meetings` 경로를 사용합니다.

자료와 자원 값은 예시입니다. 자신의 목적과 허용 예산으로 바꾸고,
[종료 코드·선택 범위·자원 결과](docs/common/process/internal_install_guide.md#preview-results)를 확인합니다.
미리보기는 Docker 연결 전에 실행할 수 있으며 파일 쓰기·네트워크 호출이 없습니다.
환경 준비와 실제 구축은 같은 프로필·범위·자원 값을 유지해 설치 안내 6~7절을 따릅니다.

각 경로에 `--build-mode bounded`를 함께 지정합니다. **TS/TR은 함께 선택할 수 있으며,
TDoc·회의록·CR·이메일은 자료 종류별로 별도 실행과 빈 DB 환경에서 구축합니다.** 선택 자료가
참조하는 다른 문서·메일은 다음 수집 범위로 직접 정합니다.
TS/TR은 WG·자료 종류·규격마다 Release 한 개를 선택합니다. 여러 규격과 판본을 조합하려면 `--document`를 사용합니다.
회의 번호 범위에는 같은 번호의 bis·전자회의도 포함하므로 `-e`·`_e`·bis가 붙은 실제 폴더를 확인합니다.
**TDoc 업무 구축은 회의 폴더 단위이며 한 회의에도 수천 건이 있을 수 있습니다.** smoke의
기고문 한 건 검증과 구분하고, 결정만 필요하면 최종 회의록 경로를 검토합니다.
`--min-free-gb`·`--max-new-gb`·`--min-memory-gb`로 디스크 여유·사용 증가량·메모리 여유의
중단 기준을 정합니다. `--min-memory-gb`는 남길 메모리이며 RAM 사용 상한은 아닙니다.
다운로드 목록과 예산을 확인하고, 재개할 때도 같은 기준과 자료를 사용합니다.

고정 대표 입력의 소량 검증과 직접 선택한 업무 범위의 구축은 각각 해당 범위의 검사 결과로
확인합니다. 회의록·CR·이메일 경로는 선택 자료의 원문·그래프·벡터를 검사합니다. TS 절의 변경
관계·기고문별 후속 최종 판정·메일의 교차 문서 연결은 필요한 선행 자료를 갖춘 전체 경로에서 확인합니다. TSG_RAN의 제공
지식 그래프·벡터 DB 구축 경로는 TR이며, 해당 이메일의 수집 기록과 구분합니다.

## 내 업무에 맞게 발전시키기

먼저 에이전트에 **원하는 결과와 관심 주제가 뜻하는 대상**을 알려주세요. CA 같은 주제도
관련 WG·규격·회의·메일을 함께 고르고, 확인할 수 있는 작은 결과부터 만듭니다.
등록된 WG의 범위 조정에는 기존 설정을 활용하고, 새로운 WG·자료 유형은 수집·파싱·적재·검색·검증을
연결하는 개발 작업으로 확장합니다.

| 하고 싶은 일 | 이어서 읽을 안내 |
|---|---|
| **선택 TDoc에 다음 회의 추가** | [선택 회의 추가 구축](docs/common/process/internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기): 완료한 환경에 명시한 회의 한 개 또는 번호 범위 추가 |
| **선택 TS/TR의 새 규격·Release 준비** | [선택 계약과 갱신 경로](docs/common/process/internal_update_guide.md#1-실행-전에-대상과-선행-상태-확인): 새로 받은 소스와 별도 데이터·DB 환경에서 구축 |
| **전체 업무 구축본의 회의·판본 갱신** | [갱신 안내](docs/common/process/internal_update_guide.md): Phase-10으로 새 회의, Phase-11로 TS·CR·TR 갱신 |
| **용어·동의어·추출 키워드 조정** | [수동 편집 설정](ontology/config/README.md): 변경 위치와 사전 재생성·검증 |
| **속성·클래스·관계 추가** | [온톨로지 안내](docs/common/process/internal_ontology_guide.md): 의미 정의부터 추출·적재·검색·검증까지 연결 |
| **다른 로컬 임베딩 모델 사용** | [임베딩 안내](docs/common/process/internal_embedding_guide.md): 모델 프로필·파일 검증과 별도 컬렉션 비교·전환 |
| **입력·보고서·분석 스킬 확장** | [사용자 매뉴얼](docs/common/process/internal_user_manual.md): 입력·작업팩·완료 조건. [확장 예시](docs/common/process/internal_agent_workflow.md#7-제공된-예시에서-자신의-기능으로-발전시킨다): CA 분석과 변경·검증·공유 순서 |
| **표·그림·수식 확인과 재추출** | [사용자 매뉴얼](docs/common/process/internal_user_manual.md#source-assets): 검색 결과에서 원본 요소 확인·TDoc 한 건 재처리. [구성 안내](docs/common/process/internal_components.md#document-assets): 사전 파싱·필요 시 추출·혼합 방식의 선택 |
| **기존 답변의 판본별 유지보수·조건 진단** | [사용자 매뉴얼 6.1절](docs/common/process/internal_user_manual.md#evidence-workflows): 단계별 입력·판단 결과·후보 검토·최종 본문 해시 기록 |
| **개인 변경을 보존하며 코드 갱신** | [갱신 안내](docs/common/process/internal_update_guide.md#7-배포-소스-갱신과-개인-변경을-함께-유지하기): 개인 브랜치·소스 변경 검토 절차 |
| **구축본 백업·복원** | [백업 안내](docs/common/process/internal_backup_guide.md): 같은 시점의 원문·코드·설정·KG·벡터 DB 보관 |

## 안내 문서 찾기

| 지금 필요한 내용 | 문서 |
|---|---|
| 도입 목적·전달 방식·첫 사용과 유지보수 | [도입·활용 가이드](docs/common/process/internal_distribution_guide.md) |
| 설계 철학·전체 구성·근거 활용 사례 | [프로젝트 소개](docs/common/process/internal_project_overview.md) |
| 설치 명령·프록시·인증서·Docker·문제 해결 | [설치 안내](docs/common/process/internal_install_guide.md) |
| 에이전트 작업·선택형 자동 위임 | [에이전트 작업 안내](docs/common/process/internal_agent_guide.md) |
| 지원 경로·사내 인수 확인·전달 준비 | [배포 점검 안내](docs/common/process/internal_deployment_readiness.md) |
| 기능별 설계와 기준 문서 전체 | [문서 색인](docs/README.md) |

<details>
<summary><strong>저장소 구성과 코드 공유 기준</strong></summary>

| 위치 | 역할 |
|---|---|
| `scripts/common/bootstrap/` | 설치·범위 준비·단계 실행·검증과 에이전트 작업팩 |
| `scripts/tsg/` · `scripts/capability/` | 자료 종류별 구축·갱신과 검색·답변·기획·보고서 도구 |
| `ontology/schema/` · `ontology/config/` | 온톨로지 정의·SHACL 제약·수동 편집 설정 |
| `.claude/skills/` · `.agents/skills/` | 같은 지침으로 준비한 Claude Code·Codex 작업 절차 |
| `docs/` | 설치·사용·설계·운영의 작업별 기준 문서 |

공통 실행 규칙의 정본은 `AGENTS.md`이며, `CLAUDE.md`는 이를 가져오는 진입 파일입니다.
`internal_release_manifest.json`은 포함 파일의 SHA와 제외 정책을,
`internal_release_diagnostics.json`은 정적 의존 검사와 추가 검토 항목을 담습니다.
각 PC의 실제 구축·기능 완료는 그 PC의 실행 결과와 검사 기록으로 확인합니다.

공유 대상은 선별한 운영 소스입니다. 원본·파싱 결과·DB·모델·개인 설정·업무 산출물과
논문·특허 관련 자료는 로컬에서 관리합니다. 원문 인용을 포함한 검토 입력은 각 PC에서 생성하고,
저장소의 `.example.json`은 빈 양식으로 사용합니다. 실제 입력은 Git 제외 경로에 둡니다.
코드 변경을 공유할 때는 [소스 업로드 점검](docs/common/process/internal_components.md)의 Git 검사와
파일 검토를 수행합니다. 압축 묶음의 `.git`은 위치 탐색을 위한 빈 저장소이며, Git 배포에는
검토한 선별 소스를 사용합니다.

</details>
""".replace("__SPECTRA_FIRST_INSTRUCTION__", FIRST_INSTRUCTION)
    docs = """# SPECTRA 사내 문서 안내

처음에는 [에이전트와 시작하기](common/process/internal_agent_workflow.md)를 읽습니다.
처음 설치부터 첫 결과까지의 순서는 시작 안내에 모았습니다. 이후에는 아래에서
**이번 작업에 해당하는 문서의 필요한 절**을 선택하세요.

| 하려는 작업 | 안내 | 찾을 내용 |
|---|---|---|
| 목적·구조 파악 | [프로젝트 소개](common/process/internal_project_overview.md) | 설계 철학·지원 범위·구성 |
| 처음 도입·팀에 전달 | [도입·활용 가이드](common/process/internal_distribution_guide.md) | 전달 구성·첫 사용·유지보수 흐름 |
| 설치·데이터 범위 선택 | [설치 안내](common/process/internal_install_guide.md) | WSL2·Docker·최소 검증·WG와 회의 선택·최초 구축 |
| 검색·답변·기획·보고서 사용 | [사용자 매뉴얼](common/process/internal_user_manual.md) | 첫 검색·입력·실행·결과 확인 |
| 온톨로지 구축·확장 | [온톨로지 안내](common/process/internal_ontology_guide.md) | 새 속성·관계의 의미 정의·추출·적재·검증 |
| 로컬 임베딩 모델 비교·전환 | [임베딩 안내](common/process/internal_embedding_guide.md) | 모델 프로필·파일 검사·별도 컬렉션 이전·검색 연결 |
| 승인 에이전트 연결 | [연결과 작업팩](common/process/internal_agent_guide.md) | 인증·현재 대화·별도 CLI·작업팩 실행 |
| 회의·규격 갱신 | [자료 갱신 안내](common/process/internal_update_guide.md) | Phase-10·11의 대상·선행 이력·검증·재개 |
| 백업·복구 | [백업 안내](common/process/internal_backup_guide.md) | 자신의 원문·설정·DB·기록 보존과 복구 |
| 환경·판본 확인 | [구성요소](common/process/internal_components.md) | 패키지·DB·기본 로컬 모델 |
| 새 분석·스킬 개발 | [시작 안내 7절](common/process/internal_agent_workflow.md#7-제공된-예시에서-자신의-기능으로-발전시킨다) | 목적별 변경 파일·CA 예시·개인 사용과 팀 공유 |
| 현재 소스의 지원·검증 범위 확인 | [배포 점검 안내](common/process/internal_deployment_readiness.md) | 실행 점검·완료 조건·선별 정책 |

## 상세 문서

구체적인 구현이나 검사를 조사할 때 아래 분류를 펼쳐 사용하세요. 위의 안내는 작업을 시작하는
순서를, 상세 문서는 해당 기능·WG·Phase의 설계와 검사 기준을 설명합니다.

`design-spec/` 아래 문서는 해당 WG·Phase의 구현 계약입니다. 설치·사용 안내와 구분해 읽으며,
색인에 개별 항목이 없는 설계 문서는 해당 Phase의 README 또는 코드 docstring의 참조로 확인합니다.

"""
    if has_english_docs:
        docs = docs.replace("# SPECTRA 사내 문서 안내\n", "# SPECTRA 사내 문서 안내\n\n[English](en/README.md) · **한국어**\n", 1)
    groups = {"기능별 사용과 검증": [], "WG별 수집·구축·갱신": [], "운영·개발 기준": []}
    document_paths = {row["path"] for row in [*report["files"], *report.get("generated_files", [])]}
    # Generated guides belong in the first export index as well as later refreshes.
    document_paths.update(path for path in REPLACED_INDEXES if path.startswith("docs/"))
    for path in sorted(document_paths):
        p = PurePosixPath(path)
        if (p.parts[0] == "docs" and p.suffix == ".md"
                and path != "docs/README.md" and not path.startswith(ENGLISH_DOCS)):
            if p.name.startswith("internal_") and p.parent.as_posix() == "docs/common/process":
                continue
            group = "기능별 사용과 검증" if p.parts[1] == "capability" else "WG별 수집·구축·갱신" if p.parts[1] == "tsg" else "운영·개발 기준"
            groups[group].append(p.as_posix()[5:])
    for label, paths in groups.items():
        if paths:
            docs += f"<details>\n<summary>{label}</summary>\n\n"
            docs += "".join(f"- [{path}]({path})\n" for path in sorted(paths))
            docs += "\n</details>\n\n"
    docs = docs.rstrip() + "\n"
    ignore = ".env\n.env.*\n!.env.example\n.git/\nlogs/\ndata/\nvectordb/\nontology/input/*\n!ontology/input/README.md\nontology/output/\nontology/intermediate/\n.venv/\n**/.venv/\n**/.venv-cpu/\n**/__pycache__/\n*.pyc\n"
    ignore += "\n# Local evidence is rebuilt from each PC's own sources.\n" + "".join(
        "/" + name + "\n" for name in sorted(LOCAL_REVIEW_OUTPUTS))
    ignore += """
# Publication working files remain on the local PC.
/docs/publication/
/scripts/publication/
/paper/
/papers/
/patent/
/patents/

# Personal answers, plans and feedback remain on the PC that generated them.
/docs/capability/answer/cases/*
!/docs/capability/answer/cases/README.md
!/docs/capability/answer/cases/sr_standards_board/
/docs/capability/answer/cases/sr_standards_board/*
!/docs/capability/answer/cases/sr_standards_board/PROMPT_TEMPLATE_fresh_session.md
/docs/capability/feature-planning/cases/
/docs/capability/answer/flywheel/cycles/
/docs/capability/answer/flywheel/pending-tasks/
/docs/capability/feature-planning/flywheel/cycles/*/*
!/docs/capability/feature-planning/flywheel/cycles/*/historical-provenance.json
/docs/capability/feature-planning/flywheel/local-cycle-commits/
/docs/capability/feature-planning/flywheel/.distribution.lock

# Generated vocabulary and pipeline state are separate from curated rules.
/ontology/config/**/domain_synonyms.json
/ontology/config/**/domain_synonyms_merged.json
/ontology/config/**/cr_domain_index.json
/ontology/config/**/section_domain_mapping.json
/ontology/config/**/tr_new_domains.json
/ontology/config/**/feature_catalog_auto.yaml
incremental_state.json
phase11_state.json
.claude/settings.local.json

# Downloaded source files, model weights and personal DB backups.
*.docx
*.doc
*.pdf
*.pptx
*.xlsx
*.zip
*.rar
*.7z
*.tar
*.tar.gz
*.mbox
*.safetensors
*.onnx
*.pt
*.pth
*.bin
*.dump
*.sqlite
*.sqlite3
*.pem
*.key
*.p12
*.pfx
"""
    agent = """# SPECTRA 사내 실행 지침

Claude Code·Codex의 공통 규칙입니다. 작업 동선은
[에이전트 시작 안내](docs/common/process/internal_agent_workflow.md)를 따르고, 이미 정한 목적·범위를
현재 PC의 설치·데이터 상태에 연결합니다. 이번 작업에 해당하는 정본만 필요한 시점에 읽습니다.
상세 문서는 [문서 색인](docs/README.md)에서 찾습니다. 개발 호스트의 개인 memory와 연구 지침은
이 묶음에 옮기지 않으며, 기존 참조가 사용하는 아래 §번호를 유지합니다.

## §0. 근거와 답변

**0.0** 문제를 문구·정의·새 측정으로 분류해 원인을 수정하고, 해당 규칙의 검사와 같은 유형의 결함도 확인합니다.
**0.1** 정확성과 실제 측정 근거를 우선하고 다른 에이전트의 보고도 실행 증거로 대조합니다.
**0.2** 통독·전수 점검으로 기록한 범위는 실제 읽고 검사한 범위와 일치해야 합니다.
**0.4** 업무용 DB의 범위는 첫 질문이나 보고서 한 건으로 정합니다. 소량 검증 후에는
`result.json`의 `PASS`와 `source_only_work_root`를 확인하고 현재 자료를 먼저 살핍니다.
첫 결과가 미정이면 무엇을 확인할지 한 가지만 묻습니다. 현재 자료로 충분하면 바로 활용합니다.
더 필요하면 선택한 원문으로 실제 지식 그래프와 벡터 DB를 만드는 **업무용 선택 구축**
(`--build-mode bounded`)을 먼저 제안합니다. WG는 관심 분야입니다. 전체 WG 수집은 사용자가
그 범위를 명시적으로 선택할 때만 진행합니다. 지원하지 않는 범위는 축소하거나 필요한 개발을 검토합니다.

수집 전에 자료 유형과 규격·Release 또는 회의·기간 등 실제 입력과 [자원 예산](docs/common/process/internal_agent_workflow.md#resource-budget)을
확정합니다. 개인 PC/서버와 전용/공유 여부를 확인하고 메모리·디스크·CPU/GPU·기존 서비스를 점검합니다.
관측값, Windows·WSL·Docker·서버의 실제 할당량, 허용한 RAM·디스크 증가량·시간을 구분합니다.
건수에는 단위와 출처를 붙이고, 용량과 시간의 미측정 값은 그대로 알립니다. 과거 전체 구축량이나
smoke 속도로 이번 작업을 예측하지 않습니다. 남은 시간은 현재 단계에서 실측한 처리량에 근거한
해당 단계의 추정치만 안내합니다. 개인 PC는 작은 범위를 순차 실행하고, 서버는 운영자와 할당 자원·
포트·저장소·독립 환경을 확인합니다. CPU/GPU용 프로필은 별도로 정합니다.

현재 제한 업무 구축은 RAN1~5의 선택 TS/TR과 규격별 Release, RAN1~5의 선택 회의 TDoc·최종 회의록,
공식 CR 팩의 WG·Release 또는 정확한 메일 메시지를 지원합니다.
TS/TR은 여러 WG·자료 종류를 함께 고르고 WG·자료 종류·규격마다 Release 한 개를 정합니다.
TDoc·회의록·CR·이메일은 종류별로 새 소스·데이터와 빈 DB 환경에서 구축합니다.
업무용 TDoc의 최소 선택 단위는 회의 폴더이며 선택 폴더의 기고문 본문 전체를 처리합니다.
한 회의도 수천 건일 수 있으므로 smoke의 기고문 한 건 검증과 구분합니다.
회의록은 목록 메타데이터와 결정, CR은 문서·본문, 메일은 선택 메시지의 독립 그래프·본문을
검사합니다. 전체 자료의 관계·최종 판정·CQ는 선행 입력을 갖춘 전체 구축과 구분합니다.
고정 대표 입력의 `--smoke`는 Phase-1~11의 대표 경로 검증이며 사용자 선택 범위의 업무 구축과
구분합니다. smoke를 준비하려고 기존 `scope.json`·`state.json`을 삭제하지 않습니다.
신규 전체 구축은 `--build-mode full`을 명시적으로 선택합니다. 기존 실행은 저장된 scope와 단계 그래프를
유지하며, 재개 명령에 `--scope`·`--build-mode`를 새로 덧붙이지 않습니다. 추가 범위는 수집량·선행 조건·자원
한도를 다시 검토합니다. 완료한 제한 TDoc 환경에 새 회의를 추가할 때는 갱신 안내의 전용 실행기로
초기 계약을 보존합니다. 제한 TS/TR의 규격·Release 추가·변경은 새 소스·데이터와 독립 DB 환경에
계획하며, 다른 자료 유형의 추가는 해당 처리 경로를 검토합니다.
**0.5** 판단은 실제 검색·표준 원문과 release 범위에 근거하며 추론·출처를 남깁니다. 기존 정답을 보고
맞추거나 근거·실험·완료 상태를 만들지 않습니다. 규칙과 그 집행 검사를 함께 검토합니다.
**0.6** 답변 작업 시 `scripts/capability/answer/answer_pipeline/system_prompt.md` §0.6과
`docs/capability/answer/flywheel/lessons/taxonomy.yaml`을 읽습니다. 실제 Qdrant 의미검색·Neo4j 근거·
조회 기록을 남겨 작성하고 감사·독립 검토·최종 본문 해시 기록으로 결과를 확인합니다. 원문 직접 열기는 검증에 사용하고,
최종 해시가 기록된 답변을 개선할 때는 새 probe와 재생성 절차를 따릅니다.
명시적 유지보수·조건 진단은 공통 실행기를 사용하고, 매 개정마다 새 케이스·조회 기록·실행 폴더를 사용해
감사·독립 검토를 수행하고 최종 본문 해시를 기록합니다.
**0.7** 변경 시점은 실행 기록·변경 이력에 두고 본문·코드 주석에는 목적과 동작을 씁니다.
**0.8** 답변 판정 시 질문의 전제·corner·대안 독해를 검토하고 조항·조건·수치를 근거 기록에 연결합니다.
맥락을 받지 않은 독립 검토자의 재유도와 대조합니다.

## §1. 환경과 호출

**1.1** VS Code 등에서 연 현재 Claude Code·Codex 대화가 이 PC의 환경과 회사 승인 설정을 확인하고
설치·로컬 구축 명령을 실행합니다. 계획 요청은 명령의 준비·다운로드·DB 쓰기 범위를 구분해 수행합니다.
`sudo`·관리자 PowerShell이 필요한 OS·CA·그룹·daemon 준비는 사용자가 직접 실행하고, 에이전트는
명령 제시와 결과 확인을 맡습니다. 일반 사용자 권한의 조회·설정·검증은 에이전트가 수행합니다.
설치·구축은 같은 일반 사용자로 실행합니다. Windows·WSL2의
Desktop/Engine 선택, Linux Ubuntu Engine 또는 운영자가 준비한 연결과 현재 세션의 Docker
접근 확인은 설치 안내 2.2절을 따릅니다.
첫 설치는 받은 사내 배포본 폴더에서 시작합니다. Git에서 받을 때는 별도 지정이 있으면
그 브랜치·태그를, 없으면 기본 브랜치를 사용합니다.
`install.sh`에서 [실행 환경](docs/common/process/internal_agent_workflow.md#installation-target)을 지정할 수 있습니다.
`--target`을 생략하면 기존 동작을 유지합니다. `--target pc`는 명시한 `--profile`이나
기존 프로필을 따르고, 새 설치에서 지정이 없으면 CPU를 사용합니다. `--target server`는
서버의 독립 환경에서 직접 실행합니다. 이때 미리보기부터 `--profile cpu` 또는 `--profile gpu`를 명시하고
`--max-new-gb`와 `--min-memory-gb`에 각각 0보다 큰 값을 지정합니다. `--min-free-gb`는 선택 사항입니다.
`install.sh --smoke --preview`가 배포 파일을 자동으로 검사하며, 통과하면 같은 폴더에서
소량 검증을 이어갑니다. 파일 불일치가 나면 [설치 안내 3.3절](docs/common/process/internal_install_guide.md#release-source-check)에
따라 기존 작업을 보존하고 배포본을 새 폴더에 받습니다.
`docker`는 보조 그룹으로 적용하고 계정의 기본 주 GID를 유지합니다. `sg`·`newgrp docker` 아래에서 설치·구축하거나 에이전트를 시작하지 않습니다.
설치 전에는 `install.sh --preview`로 선택 범위와 프로필을 확인합니다.
목적별 완성된 명령과 성공·실패 시 다음 행동은 [명령 실행과 결과 확인](docs/common/process/internal_agent_workflow.md#command-checks)을 따릅니다.
명령 자체의 종료 코드와 미리보기 JSON 전체를 확인한 뒤 선택한 실행 환경·프로필·범위·자원 옵션을 준비와 실행까지 유지합니다.
`--preview`는 읽기 전용이며, `--plan`은 가상환경·패키지·초기 입력을 준비하고 네트워크를 사용합니다.
CPU는 공식 CPU torch와 `.venv-cpu`, GPU는 `.venv`를 사용하며 기존 환경의 프로필 신원을 대조합니다.
작은 업무 범위의 `--build-mode bounded`는 RAN1~5의 TS/TR·TDoc·최종 회의록·CR·이메일을
자료별 선택 조건으로 구축합니다. 구체적인 입력과 검사 범위는 설치 안내 5.2절을 따릅니다.
TS/TR은 각 WG를 `--scope`로 명시하고 `--document WG:종류:규격:Release`로 선택합니다.
`--data-kind`는 자료 목록에서 추론하며, 명시한 경우 그 목록과 일치해야 합니다. `--document`는
`--spec`·`--release`와 함께 사용하지 않습니다. 같은 종류와 Release의 규격을 고를 때는 기존
`--data-kind TS` 또는 `--data-kind TR`에 `--spec WG:번호`·`--release N`을 함께 지정합니다.
회의 TDoc는 `--data-kind tdoc`, 최종 회의록은 별도 실행의 `--data-kind meetings`에
양끝 회의 번호 범위 또는 정확한 폴더를 명시합니다. `-e`·`_e`·bis를 포함한 실제 폴더 목록을
확인하고 순차 다운로드합니다. CR은 `--cr-pack WG:Release:공식ZIP_URL`, 이메일은
`--mail-message WG:archive_code:msg_id`로 고르고 종류별 독립 환경에 구축합니다.
선택 자료의 참조만으로 다른 원문을 추가 수집하지 않습니다. 선택 TR은 검증한 원문에서 제목·Release 등의 문서 KG와
본문 VDB를 구축합니다. 본문 청크에는 기존 파서가 읽는 절 텍스트·표 셀·캡션·수식의 선형 텍스트를
담고, 그림 내용은 원문의 이미지와 대조합니다. 영향·WorkItem·결정 판정은 별도 근거·승인 경로를 따릅니다.
OpenCode 등 다른 에이전트도 공통 지침·스킬과 실제 도구 권한을 확인해 같은 절차를 수행합니다.
현재 대화의 에이전트가 설치·구축·검색을 실행하고 판단·작성·검토를 주도합니다. 보고서·답변
유지보수·조건 진단은 준비된 입력을 읽고 응답 파일을 작성해 스크립트의 검증·재개 경로로
이어갑니다. 전체 TR의 작성·독립 검토도 각각의 산출물을 검증해 수용합니다. 별도 에이전트
CLI는 사용자가 자동 위임을 선택할 때 명시적으로 연결하는 옵션이며 기본 실행의 전제는 아닙니다.
응답 대기와 최종 완료를 구분하고 기능별 감사·독립 검토·결과 해시 검증을 유지합니다.
**1.2** 임베딩은 `scripts/common/common/embedding_registry.py`의 등록된 로컬 모델을 사용하며 기본은
고정 `BAAI/bge-m3`입니다. 다른 모델의 프로필·파일 검증·별도 컬렉션 이전은 임베딩 안내를 따르고,
본문과 질문을 등록된 모델·판본과 해당 프로필의 문서·질의 처리 규칙으로 인코딩합니다.
모델·패키지·공개 자료는 설치 PC에서 받으며 최종 판단은 회사 승인 에이전트가 수행합니다.
OpenRouter·외부 임베딩 API·자동 Gemini 호출은 사용하지 않고, 승인 범위 밖 외부 호출은 사용자 승인이 필요합니다.
Docker DB 볼륨은 영구 경로에 놓고 접속·인증은 로컬 scope·.env·compose에서 확인합니다.
자격증명 값은 프롬프트·조회 기록·배포 묶음에 옮기지 않습니다.

**1.3** 작업 시작과 각 명령·도구 호출 전에 가벼운 읽기로 자원을 확인하고, DB 기동·대량 적재·
임베딩·모델 작업 같은 무거운 단계 사이에도 다시 확인합니다. Linux/WSL의 `free -h`·
`/proc/pressure/memory`와 Docker의 `docker stats --no-stream`을 함께 봅니다. Windows 호스트를
사용한다면 그 메모리·커밋 사용량도 확인합니다. 서버에서도 호스트 여유와 함께 개별 프로세스·
컨테이너의 메모리 제한을 확인합니다.
설치 명령의 `--min-free-gb`·`--max-new-gb`·`--min-memory-gb`는 디스크 여유·파일시스템 사용 증가·
메모리 여유를 지정합니다(GB는 10억 바이트). 같은 실행의 고정 기준과 checkpoint를 재개 때 계승하며,
선택 범위의 최대 사용량은 실제 측정으로 확인합니다. `--min-memory-gb`는 남길 가용 메모리의
중단 기준이며 RAM 상한이 아닙니다. RAM 상한은 운영 환경의 실제 제한으로 설정하고 시간 예산은
계획에 사용합니다. 자동 최대 범위 추천이나 실행 시간 제한이 구현된 것처럼 설명하지 않습니다.
현재 단계에 필요한 서비스만 기동합니다. Neo4j는 선택한 WG의 인스턴스를, Qdrant는 모든 WG가
공유하는 한 개를 사용합니다. 기존 구축본의 자료 조회에는 확인한 서비스를 재사용하며,
소량 검증과 최초 구축은 설치 안내의 빈 DB·포트 조건을 따릅니다. 작은 범위의 실제 사용량을
확인한 뒤 범위를 넓힙니다. 무거운 DB 적재·임베딩·모델 작업은 기본적으로 순차 실행합니다.
메모리 부족·압력 증가·OOM 징후가 있으면 새 무거운 작업을 멈추고 동시 작업 수를 줄여 다시 확인합니다.
Neo4j 컨테이너 이름은 `axis.py`의 WG 레지스트리에서 확인하고, 공통 Qdrant 상태는
`docker compose --project-name qdrant -f scripts/common/infra/qdrant/docker-compose.yml ps`로 확인합니다.
이번 검증에서 시작한 임시 서비스만 사용을 마친 뒤 중지합니다. Neo4j는 `docker stop -t 60 <컨테이너 이름>`,
Qdrant는 같은 compose 명령의 `stop`으로 중지하여 볼륨을 보존합니다. 기존·공유 서비스는 유지합니다.
Neo4j의 종료 로그와 `docker inspect --format '{{json .State}}' <컨테이너 이름>`으로 종료 상태를 확인합니다.
종료 코드 137은 정지 유예 초과의 강제 종료에서도 발생하므로 `OOMKilled`·종료 로그와 함께 원인을 판단합니다.
메모리 확보를 위해 `down -v`나 볼륨 삭제를 사용하지 않습니다. 실제 명령·자원 관측·중지 범위를
실행 기록에 남깁니다. 상세 절차는 [에이전트 시작 안내](docs/common/process/internal_agent_workflow.md#resource-safe-execution)를 따릅니다.

## §2. 검증과 기록

**2.1** 실제 명령·입력 신원·출력·검사 결과로 상태를 기록하고 WG·release를 대조합니다.
**2.2** 소스 준비·다운로드·DB 구축·기능 인수·외부 배포는 각각 수행한 상태로 기록합니다.
**2.3** 결함은 해당 기능의 교훈 기록과 재현 명령에 남깁니다.

## §3. 구현과 기술적 판단

**3.1** 사용자가 정한 업무·데이터 범위 안에서 Spec·구현·온톨로지·CQ·검증 절차의 기술적 판단과
개선은 에이전트가 수행합니다. cardinality·class·property·relation과 CQ 설계 변경도 원문·현행
계약·실행 코드·실측을 대조해 결정하고, 변경 이유와 영향 범위를 기록합니다. 관련 계약·구현·
산출물·문서를 함께 맞추고 실제 실행과 반례·회귀 검사로 검증합니다. 구축은 해당 입력·산출 계약과
선택한 실행 경로에 정의된 게이트와 CQ를 통과한 뒤 진행하며, 실패를 감추는 기준 완화·결과 조작·근거 없는 삭제를 금합니다.
**3.7** 작업별 진행·실패·재개 조건과 증거 위치는 저장소의 실행 기록 한 곳에 연결합니다.
긴 수집·구축은 현재 에이전트가 프로세스를 유지할 수 있는 명령 도구나 일반 터미널의 Bash에서 실행하고,
업무 구축은 `run_bootstrap.py --status`의 읽기 전용 요약으로, 소량 검증은 실행 터미널과 해당 실행의
`result.json`으로 확인합니다. 도구가 장시간 실행을 유지하지 못하면
사용자에게 같은 명령의 터미널 실행을 요청합니다. 실제 프로세스 실행 여부는 기존 실행과 대조합니다. 전체 로그·회의 목록·상태 JSON을
반복해서 읽거나 임의로 `&`를 붙이지 않으며, 실행 중인 작업을 중복 시작하지 않습니다.

## §4. 온톨로지와 기능 규칙

**4.1~4.8** 온톨로지 구축·변경 작업에 진입할 때, 또는 답변·기획을 수행할 때
`docs/common/process/spectra_operations_rulebook.md` §4의 해당 절과 기능 규칙서를 읽습니다.
구축은 해당 WG·Phase 설계를, 답변·기획은 청중 분리·Cross-WG·어휘·Feature 근거 조건을
함께 확인합니다. 설치 계획은 시작 안내와 설치 안내의 해당 절을 사용합니다.
모델 호출·실제 답변 파이프라인 규칙은 §1.2·§0.6을 따릅니다.

## §5. 공통 실행 규약

**5.1** Cypher 작성 시 `docs/capability/answer/standards/query_standards.md`를 따릅니다.
**5.2** 정리 작업 시 `docs/common/standards/record_keeping_standard.md`의 보존·게이트 계약을 따릅니다.
**5.3** WG별 scope를 명시하고 경로·포트는 `scripts/common/common/axis.py`에서 얻습니다.
**5.4** 공통 실행 규칙은 `AGENTS.md`를 정본으로 사용하며 `CLAUDE.md`는 이를 가져옵니다.
상세 문서의 단일 정본을 참조하고 출력·중간 기록과 실행 소스를 구분합니다.
**5.5** 구축 실행 순서는 `scripts/common/bootstrap/stages.yaml`과 해당 계획을 따릅니다.
**5.6** 저장소 경로는 상대경로로 기록하고 루트는 실행 시 얻습니다. 업로드·공개·원격 전송은 사용자의 별도 배포 지시에 따릅니다.
개인 코드를 공유할 때는 원문·산출물을 로컬에 두고 stage 뒤 `check_source_only_git.py --staged`와 diff를 확인합니다([코드 공유 절차](docs/common/process/internal_components.md#개인-구축본에서-코드만-공유하기)).
"""
    cases = """# 로컬 질문 케이스

## 새 질문과 조회 기록

`prepare_agent_task.py --kind answer`로 새 질문의 작업팩을 준비하고 승인 에이전트가
[연결 안내](../../../common/process/internal_agent_guide.md)와 답변 규칙서에 따라 케이스를 만듭니다.
질문 하나마다 새 ID를 사용하고 원문·답변·감사 결과·검색 증거를 해당 ID로 연결합니다.
각 PC에서 받은 원문과 질문으로 케이스를 준비합니다.
`retrieval_log.json`은 **조회 기록**입니다. 이 파일과 `bodies_ref`가 가리키는 본문 파일을
함께 보존합니다. 기록 도구는 본문 SHA-256과 실행 식별자를 파일명에 넣고 조회 기록에 연결합니다.

<a id="답변-재생성과-반례-보존"></a>
## 답변 재생성과 반례 보존

[답변 규칙서 §0.11·Rule 35](../../../../scripts/capability/answer/answer_pipeline/system_prompt.md)의
재생성 절차를 따릅니다. 기존 답변을 수정하는 대신 지적 사항으로 새 검색을 준비하고,
조회 기록·주장별 근거·본문·감사 결과를 새 실행에서 생성합니다.

재생성 전에는 기존 답변을 활성 케이스 밖의 Git 제외 `logs/` 실행 폴더로 옮깁니다.
처음부터 독립적으로 다시 작성하는 동안에는 그 답변을 열거나 입력에 포함하지 않습니다.
이전 조회 기록과 가져온 본문은 당시 답변의 경로·해시와 함께 보존하고, 새 실행의 기록과 구분합니다.
재생성 사유·다시 실행한 probe·새 본문 해시는 기록 도구의 재생성 절차로 남깁니다.

게이트의 반례로 보존할 가치가 있다면 재생성 완료 후 별도의 회귀 테스트 입력으로 관리합니다.
결함의 재현 조건, 기대하는 검사 결과와 보존 이유를 해당 테스트에 적고,
원문·개인 질문이 포함된 자료는 로컬 Git 제외 경로에 보관합니다. 활성 답변 파일은 새 결과를
가리키며, 폐기본을 케이스에 되돌려 놓는 별도 파일명 관례는 사용하지 않습니다.
기록의 보존·정리는 [기록 관리 기준](../../../common/standards/record_keeping_standard.md)을 따릅니다.
"""
    template = """# 승인 에이전트 질문 작업

`scripts/common/bootstrap/prepare_agent_task.py --kind answer --input <질문파일>
--case-id <새_ID> --output <새_작업팩_폴더>`로 작업 지시문 task.md와 질문 입력·참조 문서 SHA를 기록한 task.json을
만든 뒤 그 지시를 수행합니다. 실제 검색·감사·독립 검토 결과와 최종 본문 해시 기록을 근거로 완료를 기록합니다.
"""
    feature_tools = (
        '# Feature 기획 운영 도구\n'
        '\n'
        '입력 feature에서 실제 KG·VDB 근거를 모으고 구현 기획 자료를 만듭니다. 설치와 첫 입력 파일 작성은 [사용자 매뉴얼](../../../docs/common/process/internal_user_manual.md), Step별 계약은 [처리 절차](../../../docs/capability/feature-planning/steps/process.md)를 따릅니다.\n'
        '\n'
        '`run_case.py`는 Step 0 해석, 1 레이어 조사, 2 교차 연결, 3 WI 활동, 4 study·웹 보강, 5a 제약 재검토, 5b 정의 위치, 6 합성을 실행합니다. 도구가 표시한 판단 필요 항목과 웹 근거 부족 항목은 승인 에이전트가 실제 근거로 해결하고 `synthesis.json` 입력으로 재생성합니다. 5a·5b는 재개 번호 5에 해당합니다.\n'
        '\n'
        '유지보수 후보는 `synthesis.json`에 반영해 필요한 근거 조회와 Step 6 재렌더링을 수행합니다. `--close --evidence-workflow`는 최종 렌더 본문과 검토한 실행 기록을 해시로 연결합니다. [사용자 매뉴얼](../../../docs/common/process/internal_user_manual.md#evidence-workflows)의 입력·검토 절차를 따릅니다.\n'
        '\n'
        '설치 안내와 사용자 매뉴얼의 데이터를 구축한 실행용 코드 폴더에서 절대 경로 `$PY`를 그대로 사용합니다. 첫 예제는 소량 검증으로 구축한 TS 38.211의 PUSCH를 사용합니다. LTM 등 다른 feature는 필요한 규격·회의를 구축한 업무 범위에서 선택합니다.\n'
        '\n'
        '```bash\n'
        '"$PY" -B scripts/capability/feature-planning/run_case.py --feature "PUSCH physical resource mapping" --case-id first_pusch --case-dir docs/capability/feature-planning/cases/first_pusch\n'
        '```\n'
        '\n'
        '합성·실제 근거 대조·필요 검사·독립 검토를 마친 뒤 본문 해시 기록 → UI 생성 → 최종 감사를 순서대로 실행합니다.\n'
        '\n'
        '```bash\n'
        '"$PY" -B scripts/capability/feature-planning/run_case.py --case-id first_pusch --case-dir docs/capability/feature-planning/cases/first_pusch --close\n'
        '"$PY" -B scripts/capability/feature-planning/build_feature_ui.py --case-dir docs/capability/feature-planning/cases/first_pusch\n'
        '"$PY" -B scripts/capability/feature-planning/audit_feature_plan.py --case-dir docs/capability/feature-planning/cases/first_pusch\n'
        '```\n'
        '\n'
        '기존 전체 색인을 보존할 때만 UI 명령에 `--no-index`를 붙입니다. `--close`는 본문 해시를 기록하며 품질 감사를 대신하지 않습니다. UI는 이 해시와 본문 일치를 요구합니다. 본문 해시 기록 전 감사는 해시 기록 누락·UI 실패가 나올 수 있는 진단이며 최종 인수는 위 순서의 마지막 감사로 확인합니다. 본문을 바꾸면 필요한 검토 후 본문 해시 기록·UI 생성·최종 감사를 다시 실행합니다. 새 판본은 `promote_case.py`, 실제 이전/현재 판본 비교는 `evaluate_evolution.py`의 현재 `--help`와 flywheel 스킬 절차를 사용합니다. 도구 종료·작업팩 준비와 본문 품질 인수는 각각 기록합니다.\n'
        '\n'
        '`check_feature_*`와 `audit_feature_plan.py`가 원래 의미·인용·독자·레이어·판단·UI 계약을 평가합니다. 전체 검사 집합의 정본은 `scripts/common/data-integrity/run_all_integrity_checks.py`이며 `--strict`로 실패 종료코드를 받습니다. `test_*` 합성·변이 시험은 해당 경계 변경 때 실행하고 실제 검색·기획 검토 결과와 구분합니다.\n'
        '\n'
        '## 배포용 flywheel 저장소\n'
        '\n'
        '배포 준비기는 `prepare_flywheel_distribution.py`로 원래 교훈의 ID·참조·enforced·역사 상태·수치를 보존합니다. 제외한 개인 사례는 분류·해시·개수와 최소 이력 메타데이터로 표시합니다. 이 메타데이터는 새 PC의 실행·완료 근거와 구분합니다. 새 PC의 로컬 사이클은 빈 상태에서 시작합니다. Git clone 뒤 운영 디렉터리는 첫 feature 실행에서 생성되며 독립 저장소 검사는 아래 준비 명령을 사용할 수 있습니다.\n'
        '\n'
        '```bash\n'
        '"$PY" -B scripts/capability/feature-planning/prepare_flywheel_distribution.py --prepare-runtime .\n'
        '"$PY" -B scripts/capability/feature-planning/check_feature_flywheel_store.py\n'
        '```\n'
        '\n'
        '실제 피드백은 `--target-root . --append-cycle <새_fp-cycle_ID> --feedback <저장소_내_UTF8파일> --name <검토명>`으로 append-only 기록합니다. 새 기록은 열린 사이클이며 품질 승인·개선 완료를 뜻하지 않습니다. 사이클 기록 변조·중단된 불완전 기록·기존 ID 덮어쓰기는 거절합니다. `test_flywheel_distribution.py`와 `test_flywheel_store_gate.py`는 생성·변조 거절 경계를 확인합니다. 논문·사내 비공개 사례 본문과 개발용 역사 replay는 이 전달본의 실행 입력에 포함하지 않습니다.\n'
    )
    domain_tools = (
        '# 도메인 어휘 생성과 검증\n'
        '\n'
        'WG 수동 base와 새 Phase-3/4/5 산출물에서 도메인 사전을 재생성합니다. WG별 결과는 `ontology/config/tsg/RAN/formal/RAN{N}/domain_synonyms.json`에 생성됩니다. `curated_vocabulary.py`가 수동 base·global base·keywords의 출처와 신원을 확인합니다. 이전 개발 DB의 파생 사전을 초기 입력으로 복사하는 대신 bootstrap의 `--fresh` 경로를 사용합니다.\n'
        '\n'
        '| 순서 | 도구 | 입력과 역할 |\n'
        '|---|---|---|\n'
        '| 01 | `01_extract_section_domains.py` | Phase-3 Section 제목·계층의 도메인 매핑 |\n'
        '| 02 | `02_extract_cr_domains.py` | Phase-4 CR 본문과 modifiesSection 인덱스 |\n'
        '| 03 | `03_extract_tr_domains.py` | Phase-5 TR·TRImpact의 새 도메인 |\n'
        '| 04 | `04_merge_domain_synonyms.py --fresh` | 직접 편집한 설정과 이번 추출 결과 병합 |\n'
        '| 05 | `05_validate_mapping.py` | 참조·매핑 커버리지의 원래 검증 |\n'
        '| 08 | `08_merge_wg_synonyms.py` | 명시한 WG 결과의 출처를 유지한 통합 |\n'
        '\n'
        '실행 전 해당 WG의 선행 Phase 산출물을 준비합니다. bootstrap은 `stages.yaml`의 순서·입출력 계약을 사용합니다. 단일 WG의 수동 재생성 예는 다음과 같습니다.\n'
        '\n'
        '```bash\n'
        'python3 -B scripts/tsg/RAN/domain-vocab/01_extract_section_domains.py --wg RAN1\n'
        'python3 -B scripts/tsg/RAN/domain-vocab/02_extract_cr_domains.py --wg RAN1\n'
        'python3 -B scripts/tsg/RAN/domain-vocab/03_extract_tr_domains.py --wg RAN1\n'
        'python3 -B scripts/tsg/RAN/domain-vocab/04_merge_domain_synonyms.py --wg RAN1 --fresh\n'
        'python3 -B scripts/tsg/RAN/domain-vocab/05_validate_mapping.py --wg RAN1\n'
        'python3 -B scripts/tsg/RAN/domain-vocab/08_merge_wg_synonyms.py --wgs RAN1\n'
        '```\n'
        '\n'
        '수동 base·keywords를 바꾼 경우 기존 출력의 개인 편집을 먼저 직접 편집하는 설정 파일로 옮겨 백업한 뒤 위 `04 --fresh` 경로로 반영합니다. `--fresh`는 기존 출력의 손편집을 입력으로 읽지 않습니다. `run_pipeline.py --wg RAN1`은 기존 출력 기반의 증분 병합으로 그 손편집을 보존하며, 새 base 변경을 반영할 때는 위 재생성 경로를 선택합니다. 여러 WG 통합은 `--wgs RAN1 RAN2` 또는 bootstrap의 `--scope-file logs/common/bootstrap/scope.json`을 사용하며 명시한 WG의 결과가 모두 필요합니다.\n'
        '\n'
        '`phase3_sections.py`는 절 키, `domain_utils.py`는 문자 검색·동의어 확장·키워드 경계를 공유합니다. `audit_capability_mapping_coverage.py --strict`는 L4 핵심 용어·읽기 상태를 검사하며 매핑 정확도 판정과 구분합니다. `apply_base_to_ran.py`는 기본 dry-run, 명시 `--apply`에서 선언된 그룹만 반영합니다.\n'
        '\n'
        '01~05·08과 BASE 그룹 반영은 같은 JSON 저장 함수를 사용합니다. 직렬화·임시 파일 쓰기·동기화를 마친 뒤 파일 하나를 교체하며, 교체 전에 실패하면 기존 내용과 권한을 보존하고 임시 파일을 정리합니다. 파일 여러 개나 WG 여러 개를 하나의 트랜잭션으로 처리하는 방식은 아니므로, 중간에 중단되면 해당 단계부터 다시 실행합니다.\n'
        '\n'
        '운영 회귀는 `test_fresh_domain_vocabulary.py`, `test_extract_section_domains.py`, `test_merge_wg_synonyms.py`, `test_domain_utils.py`, `test_audit_capability_mapping_coverage.py`, `test_apply_base_to_ran.py`를 사용합니다. 합성 fixture 결과는 실제 전체 사전 정확도·전체 WG 구축 인수와 구분합니다. 실제 선택 입력·CQ·산출물의 결과는 해당 실행 기록에 남깁니다.\n'
    )
    integrity_tools = (
        '# scripts/common/data-integrity/ — 저장소 무결성 검사 · 수리 도구\n'
        '\n'
        '**저장소의 데이터 · 문서 · 코드가 항상 지켜야 하는 조건을 검사하고, 어긋난 것을 바로잡는 도구를 둔다.**\n'
        '\n'
        '성격이 다른 다섯 종류가 함께 있다. 검사들을 한꺼번에 실행하는 **실행기**, 실행기가 부르는 **검사**,\n'
        '검사가 결함을 실제로 잡는지 확인하는 **검사 시험**, 검사가 찾은 문제를 고치거나 측정하는 **수리 · 측정\n'
        '도구**, 그리고 여러 검사가 함께 쓰는 **공용 모듈**이다.\n'
        '\n'
        '## A. 실행기 — 어떤 검사가 실행되는지의 기준\n'
        '\n'
        '이 실행기는 코드에 등록된 검사만 실행한다. `scripts/common/validation/` 전체나 `test_*.py`를\n'
        '자동으로 수집하지 않는다. 단계별 구축 게이트와 단위 시험은 각각의 실행 절차를 따른다.\n'
        '`--release --list`는 배포용 합성·정적 회귀의 실행 목록을 보여 줍니다. `--release`는\n'
        'manifest의 files·generated_files를 대조하고 검사를 순차 실행한 뒤 같은 후보 SHA에\n'
        '결과를 연결합니다. 실제 모델·DB·다운로드는 별도 소량 구축에서 확인합니다.\n'
        '`--with-cq`는 실제 KG를 조회하는 CQ 회귀 검사를, `--with-parity`는 파싱 트리와 벡터 컬렉션의\n'
        '신원 대조 및 청크 이름 검사를 추가하므로 필요한 DB와 데이터 범위를 먼저 확인한다.\n'
        '\n'
        '| 파일 | 하는 일 |\n'
        '|---|---|\n'
        '| `run_all_integrity_checks.py` | 어떤 검사가 실행되는지의 **기준**. 실행하는 검사 가운데 일부는 다른 폴더(`../validation/` · `scripts/capability/feature-planning/`)에 있다 |\n'
        '\n'
        '**검사 목록과 개수는 실행기에서 확인한다.** 목록을 중복 관리하면 한쪽만 갱신되어 두 목록이\n'
        '달라질 수 있다. 무엇이 실행되는지 알고 싶으면 실행기 파일을 연다([CLAUDE.md](../../../CLAUDE.md) §5.2).\n'
        '\n'
        '목록이 맞는 기본 실행은 실패를 요약하고 종료코드 0을 돌려준다. `--strict`를 붙이면 도구 실패나\n'
        'timeout이 하나라도 있을 때 종료코드 1이다. 헤더 목록과 등록된 검사 순서가 어긋나면 모든 모드에서\n'
        '종료코드 1이며, 그 경우에도 등록된 검사는 계속 실행한다.\n'
        '\n'
        '실행기가 부르는 검사 가운데 `detect_baseline_drift.py` 는 CQ 기준값(baseline)의 Cypher 를 실제 KG 측정값과\n'
        '대조해 낡은 기준값을 찾는다. §5.2 가 **기준값 자동 갱신을 금지**하므로 이 검사는 어긋난 것을 보여 주기만\n'
        '하고 고치지 않는다. 고칠지는 사람이 판단한다.\n'
        '\n'
        '## B. 검사 시험 — `test_*.py`\n'
        '\n'
        '`test_*.py`에는 `unittest.TestCase` 기반 시험과 `main()`을 직접 실행하는 독립 시험이 함께 있다.\n'
        "`python3 -B -m unittest discover -s scripts/common/data-integrity -p 'test_*.py'`는 전자를\n"
        '수집한다. 후자는 해당 파일을 `python3 -B <파일 경로>`로 실행한다. import 또는 수집 성공만으로\n'
        '독립 시험의 시나리오가 실행된 것으로 세지 않는다. 시험 파일 이름은 대상 이름에서 따오며,\n'
        '목록은 `ls scripts/common/data-integrity/test_*.py`로 확인한다.\n'
        '\n'
        '시험은 정상 입력 하나와 **일부러 망가뜨린 입력 여러 개**를 넣어, 망가뜨린 입력마다 검사가 실제로 FAIL 하는지\n'
        '확인한다. 통과하는지만 확인하는 시험은 검사가 제대로 동작한다는 근거가 되지 못한다.\n'
        '\n'
        '`test_audit_domain_vocab_4_layer.py` 는 합성 사전 감사 응답으로 L4의 정상·오류\n'
        '혼합, 커버리지·alias 조건과 strict 종료코드를 확인한다. 실제 사전 감사 프로세스나\n'
        '답변 파이프라인을 실행하지 않는다.\n'
        '\n'
        '`check_resident_rule_pointers.py`는 `AGENTS.md`의 파일·절 참조를 검사한다. `CLAUDE.md`를\n'
        '명시해도 `@AGENTS.md`가 가져오는 같은 정본을 검사하며, 기존 저장소에 `AGENTS.md`가\n'
        '없으면 `CLAUDE.md` 본문을 사용한다. `test_check_resident_rule_pointers.py`는 import\n'
        '누락, 끊긴 참조와 없는 절, 읽기 조건과 본문 중복을 합성 입력으로 확인한다. 다운로드\n'
        '안내와 일반 줄바꿈을 규칙 위반으로 판정하지 않으며, 에이전트의 실제 문서 열람 여부는 검사하지 않는다.\n'
        '\n'
        '`test_check_absolute_paths.py` 는 임시 Git 저장소로 경로 위반·면제와 본문 검사 수를\n'
        '확인한다. 본문 검사 0건이면 바이너리 제외만 있는 경우는 `SKIP`·exit 0, 열지 못한\n'
        '추적 항목이 있는 경우는 `ERROR`·exit 2다. 실제 저장소 전체의 경로 위반 수를 측정하지 않는다.\n'
        '\n'
        '`test_corpus_bundle_loss_gate.py` 는 `main()` 실행 때 임시 코퍼스와 baseline을 만든다.\n'
        '모듈을 import하는 것만으로는 파서를 불러오거나 시험 시나리오를 실행하지 않는다.\n'
        '회의 문서와 CR 문서의 별도 분기에 깨진 링크만 있어도 일반 검사와 동결이 실패하고,\n'
        '기존 baseline 바이트와 새 baseline의 부재가 보존되는지 확인한다.\n'
        '\n'
        '`test_check_compose_bind_paths.py` 는 임시 YAML과 경로로 bind의 실재·부재, 탐색 범위와\n'
        '파싱 실패를 확인한다. 검사한 bind가 0건이면 경로 실재를 판정하지 않고 `SKIP`·exit 0으로\n'
        '끝낸다. 이 시험은 Docker나 실제 서비스의 마운트 상태를 측정하지 않는다.\n'
        '\n'
        '`test_check_common_hub_consumers.py` 는 합성 허브로 호출부·공개 심볼과 관측 상태를\n'
        '확인한다. 허브 모듈이 없거나 허브 선언을 하나라도 파싱하지 못하면 판정을 거부한다.\n'
        '호출부 후보의 파싱 실패는 이름으로 적으며, 이 시험은 실제 저장소의 호출부 수를 측정하지 않는다.\n'
        '\n'
        '`test_check_chunk_name_uniqueness.py` 는 로더의 순수 ID 생성 함수와 합성 청크로\n'
        '이름 겹침·누락을 확인한다. 누락 계수는 표시 표본 20개로 제한하지 않으며,\n'
        '요청 범위에서 읽은 청크의 합계가 0이면 빈 행은 `SKIP`으로 표시하고 검사에 실패한다.\n'
        '\n'
        '`test_check_wg_example_fidelity.py` 는 WG 사용 예시의 위반·정당한 교차 언급과\n'
        '관측 상태를 확인한다. 읽은 WG 스크립트가 0개면 `SKIP`으로 종료코드 0을 돌려주며,\n'
        '사용 예시의 적합성을 판정하지 않는다. 검사 경로가 디렉토리가 아니면 실패한다.\n'
        '\n'
        '`test_check_config_knob_liveness.py` 는 직접·헬퍼 경유 소비와 미소비 필드·설정 키를\n'
        '확인한다. 판정 범위에서 읽은 설정 파일이 전부 합쳐 0이면 무판정으로 실패한다.\n'
        '다른 TSG나 Phase-11에만 있는 설정은 Phase-10 설정 파일의 관측을 대신하지 않는다.\n'
        '\n'
        '`test_archive_format_mismatch_gate.py` 는 `main()` 실행 때 합성 입력과 임시 baseline 을 만든다.\n'
        '모듈을 import 하는 것만으로는 그 시나리오를 실행하지 않는다.\n'
        '\n'
        '`test_check_unextracted_inputs.py` 는 임시 ZIP으로 무관측 검사·동결 거부와 기존 backlog\n'
        '처리를 확인한다. 검사한 입력 신원이 전부 합쳐 0이면 기준값을 읽거나 쓰기 전에 실패한다.\n'
        '입력이 있는 미변환 backlog는 계속 출력하며 종료코드에는 싣지 않는다.\n'
        '\n'
        '`test_check_source_slot_purity.py` 는 생성기 정보·같은 이름의 `.doc` 파일 존재에 따른 후보 판정과\n'
        '최소 대상 조건을 확인한다. 시험용 최소값이 0 이하라도 검사 대상 0은 실패한다.\n'
        '\n'
        '`test_check_derived_slot_accountability.py` 는 이름 짝·선언 입력 조건과 최소 대상을\n'
        '확인한다. 시험용 최소값이 0 이하이거나 슬롯 수를 채워도 훑은 이름이 전부 합쳐 0이면\n'
        '실패한다. 이름·경로 존재는 실제 변환 이력이나 재현 가능성의 증명이 아니다.\n'
        '\n'
        '`test_check_embedding_space_declaration.py` 는 모형 응답으로 선언 누락·차원 불일치와\n'
        '대조하지 못한 경우의 SKIP 표시를 확인한다. 이름 붙은 다중 벡터도 선언은 필요하며,\n'
        '차원 대조 성공은 실제 적재 모델이나 벡터 공간의 동일성 증명이 아니다.\n'
        '\n'
        '`test_check_corpus_extraction_residue.py` 는 합성 폴더로 잔재 판정·출력과 무대상 실패를\n'
        '확인한다. `__MACOSX` 디렉토리는 하위까지 한 건으로 세며, 다른 하위 폴더는 계속\n'
        '탐색한다. 검사 자체는 파일을 제거하지 않는다.\n'
        '\n'
        '`test_record_unconvertible_reasons.py` 는 분류되지 않은 파일의 비기록·양성 대조 실패 시\n'
        '중단과 변환 불가 사유 기록의 관측 범위를 확인한다. 통계의 상대 경로는 프로젝트 루트 기준으로\n'
        '읽고, 절대 경로는 루트 안에서 같은 키로 모으며 루트 밖 경로는 원래 표기를 유지한다.\n'
        '\n'
        '`test_doc_conversion_debt_gate.py` 는 합성 이름·파일 시작 바이트·변환 불가 사유 기록 경로로 후보 제외와\n'
        '미설명·stale·계수 대조 정책을 확인한다. 같은 이름의 다른 확장자 파일이나 `PK` 두 바이트는 변환 성공·\n'
        '유효한 ZIP·OOXML의 증명이 아니며, 사유 기록 경로의 존재는 원인 설명의 검증이 아니다.\n'
        '입력 머리 읽기 오류는 후보를 제외하지 않는다. 합성 open/read 오류로 미설명 후보의\n'
        '측정·동결 차단과 baseline 바이트 보존을 확인하며, 사유 기록에 있는 후보는 기존 정책을 따른다.\n'
        '\n'
        '## C. 실행기가 부르지 않는 검사 — 남겨 두는 이유\n'
        '\n'
        '[record_keeping_standard.md](../../../docs/common/standards/record_keeping_standard.md) §1.1 은 작업이\n'
        '끝난 도구를 기본적으로 `git rm` 으로 지우고, 다시 실행할 가치가 있을 때만 **이유를 적어** 남기도록 한다.\n'
        '아래 검사는 실행기가 부르지 않으므로 남겨 두는 이유를 적는다.\n'
        '\n'
        '| 파일 | 남겨 두는 이유 |\n'
        '|---|---|\n'
        '| `audit_docs_consistency.py` | 온톨로지 · 용어 사전 · Feature catalog 변경 뒤 지정 파일의 키워드 누락을 찾는 보조 감사다. 파일마다 `any_of` 중 하나의 존재만 보며 갱신 이력·내용 정합·실제 KG 값은 확인하지 않는다. 변경 작업 때 실행한다 |\n'
        '| `audit_domain_vocab_4_layer.py` | vocab 통합 작업 때 코드·context·프롬프트의 문자열·규칙 번호와 사전 감사의 커버리지를 확인한다. 사전 읽기 오류는 실패로 남기며, 통과해도 실제 호출·LLM 전달·답변 적용·alias 정확성을 입증하지 않는다 |\n'
        '\n'
        '## D. 수리 · 측정 도구 — 남겨 두는 이유\n'
        '\n'
        '**검사는 어긋났다는 사실만 알려 주고, 실제로 바로잡는 것은 여기 있는 도구들이다.** 짝이 되는 검사가\n'
        '실행기에서 계속 실행되는 한 이 도구도 다시 쓰이므로, 일회성 결과물이 아니라 도구로 남겨 둔다.\n'
        '\n'
        '| 파일 | 짝이 되는 검사 | 남겨 두는 이유 |\n'
        '|---|---|---|\n'
        '| `dedupe_source_slot.py` | `check_source_slot_purity` | 이번 실행에서 전체 해시가 같은 source 파일만 하드링크로 잇고 탐색 경로는 유지한다. 고유한 임시 폴더에서 링크를 교체하며, `test_dedupe_source_slot.py` 가 기존 임시 이름·교체 실패·겹친 교체를 확인한다. 코퍼스가 늘어날 때 다시 조사할 수 있도록 남긴다. 순도 검사는 일부 가공본 후보를 찾으며 모든 쓰기의 무해성이나 원본성을 보증하지 않는다 |\n'
        '| `measure_encoder_token_budget.py` | `check_embedding_token_budget` | 검사는 *코드*가 한도와 같은 기준으로 토큰을 세는지를 보고, 이 도구는 *코퍼스*가 그 한도 안에 들어가는지를 측정한다. 🔴 **측정 결과만 남기고 측정 코드를 지우면, 나중에 그 수치가 틀렸다는 지적을 받았을 때 무엇이 틀렸는지 확인할 방법이 없다** |\n'
        '| `record_unconvertible_reasons.py` | `check_doc_conversion_debt` | 이 검사의 미해결 건수는 문서를 실제로 변환해서 줄일 수도 있고, 변환할 수 없는 이유를 적어서 줄일 수도 있다. 이유를 **추측으로** 적으면 검사만 통과하고 문제는 그대로 남는다. 이 도구는 파일의 바이트 표지와 과거 변환 기록을 적고, 어느 규칙에도 해당하지 않으면 기록하지 않는다. 이름 바이트열은 실제 OLE 스트림·무결성·손상 원인이나 변환 불가능성의 증명이 아니다 |\n'
        '| `recover_mislabeled_archives.py` | `check_archive_format_mismatch` | 확장자가 다른 source 아카이브를 조사해 7z 로 풀 수 있다고 판정한 입력을 derived 슬롯으로 회수한다(`--apply`). 검사와 수리는 `survey()` · `SURVEY_BUCKETS` 를 함께 쓰며, 새로 수집할 때마다 다시 조사할 수 있도록 남긴다 |\n'
        '| `validate_tdoc_list_xlsx.py` | — | Phase-0 에서 받은 xlsx 가 Tdoc List 인지 Participant List 인지 구분한다. `--strict` 로 CI 에 넣을 수 있고, **새 WG 데이터를 들여올 때마다** 다시 실행한다 |\n'
        '\n'
        '## E. 공용 모듈\n'
        '\n'
        '| 파일 | 하는 일 |\n'
        '|---|---|\n'
        '| `source_slot.py` | **`source` 폴더에 파일을 쓰는 코드는 이 공용 모듈을 사용한다.** 같은 inode를 공유하는 다른 경로의 내용을 보존하도록 새 inode에 쓰며, 호출마다 대상 파일과 같은 상위 디렉터리에 고유한 임시 폴더를 만들어 기존 임시 파일과 동시 호출의 파일을 구분한다. `test_source_slot.py` 가 기존 임시 이름의 하드링크와 겹친 쓰기도 확인한다. 배포 제외 개발 검사의 aria2c 가드·임시 이름 검사는 원본 개발 저장소에서 관리한다 |\n'
    )
    config_index = """# 도메인 용어와 수동 설정

업무 용어·동의어·추출 키워드를 선언하고, 각 PC에서 받은 자료와 함께 WG별 사전을 생성합니다.
먼저 바꾸려는 대상에 맞는 설정 파일을 고릅니다.

| 직접 편집하는 설정 파일 | 바꾸는 내용 |
|---|---|
| `domain_synonyms_base.json` | 공통 `synonyms` 그룹의 정의·용어 |
| `tsg/RAN/formal/<WG>/domain_synonyms_base.json` | WG별 `synonyms`와 사용할 공통 그룹 `metadata.global_groups` |
| `tsg/RAN/formal/<WG>/domain_keywords.json` | `section_domain_keywords`·`text_domain_keywords`·`new_domain_keywords` 등 추출 기준 |
| `block_keyword_mapping.json` | 블록 리포트의 도메인 매핑 |
| `feature_catalog.yaml`·`feature_catalog_schema.yaml` | 기능 카탈로그와 항목 계약; [카탈로그 안내](FEATURE_CATALOG_README.md) 참조 |

WG base의 `metadata.source_boundary`는 `curated-v1`을 유지합니다. 원문 근거로 승인된 별칭은
해당 provenance·SHA 계약을 함께 확인합니다. 직접 편집한 설정에는 업무상 의미와 자료 출처를 기록합니다.
원문 인용을 담는 개인 검토 입력은 설치 안내의 로컬 입력·Git 제외 경로에서 생성합니다.

`ts_source_context_splits.json.gz`는 새 PC에서 빈 출처 분할 계획으로 시작합니다.
일반 TS 파싱은 내려받은 원문으로 진행하며, 개별 판본의 추가 분할 검토를 등록하면
그 판본의 원문 SHA와 출처·토큰 검사를 함께 적용합니다. 원문이 담긴 개인 계획은 로컬에 보관합니다.

`domain_synonyms.json`·`domain_synonyms_merged.json`·`section_domain_mapping.json`·
`cr_domain_index.json`·`tr_new_domains.json`은 각 PC의 자료에서 재생성하는 산출물입니다.
직접 편집한 설정의 변경은 [어휘 도구 안내](../../scripts/tsg/RAN/domain-vocab/README.md)의
선행 입력·01→02→03→04 `--fresh`→05→08 순서로 반영합니다. 기존 출력에 직접 편집한 내용은
먼저 직접 편집하는 설정 파일로 옮기고 백업합니다. 새 생성 결과와 선택 WG의 출처·검사를 확인합니다.

답변 검색·도메인 도구·회의 및 추이 리포트는 사전을 읽어 용어 맥락·분류에 사용합니다.
최신 사전은 이를 사용하는 도구를 새로 실행해 확인하고, 변경한 용어가 실제 질문·검색·리포트에
어떻게 사용되는지 대조합니다. 의미검색 probe는 전달받은 query를 임베딩하므로 원하는
검색어도 함께 설계합니다. 어휘 변경만으로 기존 벡터를 다시 만들 필요는 없으며,
chunk·벡터 payload·모델을 바꾸면 [임베딩 안내](../../docs/common/process/internal_embedding_guide.md)를 따릅니다.

새 속성·관계는 [온톨로지 안내](../../docs/common/process/internal_ontology_guide.md#사용자-속성관계-확장하기),
개인 분석·스킬은 [에이전트 작업 안내](../../docs/common/process/internal_agent_workflow.md#7-제공된-예시에서-자신의-기능으로-발전시킨다)에서 이어갑니다.
"""
    feature_index = """# Feature 카탈로그를 자신의 업무에 맞게 확장하기

`feature_catalog.yaml`은 공통 Feature 정의·동의어·규격 매핑·혼동을 구분할 그룹을 선언합니다.
항목 필드는 `feature_catalog_schema.yaml`에 설명되어 있습니다. 실제 검사는
`scripts/common/ontology/validate_feature_catalog.py`에 구현된 조건을 사용합니다.
답변 검색 `retrieve.py`, 답변 감사 `audit_answer.py`와 기능 기획 도구가 이 카탈로그를 사용합니다.

## 새 항목과 근거를 반영하는 순서

1. 원하는 기능의 의미·별칭·관련 규격·판본을 정하고 기존 항목과의 중복을 대조합니다.
2. 자신의 원문에서 정의·구성 관계와 위치를 검토하고 현재 YAML 양식으로 항목을 작성합니다.
3. 실제 로컬 원문·검토 manifest를 준비하고 `validate_feature_catalog.py`의 현재 `--help`와 원래 검사를 사용해 정의·관계 계약을 확인합니다. `--source-only --strict`는 이 원문 입력을 검사하고, 일반 `--strict`는 실제 Qdrant 참조도 확인합니다.
4. 그래프에 확정할 관계는 [개인 원문에서 검토 입력 만들기](../../docs/common/process/internal_ontology_guide.md#개인-원문에서-검토-입력-만들기)에 따라 실제 엔드포인트·판본·위치·SHA·인용을 가진 로컬 단언으로 준비합니다.
5. 해당 Feature 생성·적재·CQ와 실제 검색·기획 결과를 대조합니다. 이후 판본 갱신에서도 같은 근거 계약을 확인합니다.

카탈로그의 `curation_metadata`는 수동 정의의 상태를 기록합니다. 각 PC에서 확정하는 그래프
관계는 그 PC의 검토 입력과 원문 검증 결과로 확인합니다. 원문 인용이 담긴
`feature_catalog_evidence.json`과 `feature_grounding_assertions.json`은 로컬 Git 제외 입력입니다.

검토 manifest가 없거나 빈 양식의 `reviewStatus`가 `awaiting_local_review`이면,
`--source-only --strict`가 단언·근거 0건으로 종료할 수 있습니다. 이는 검토 대기 상태이며,
정의·관계의 검증을 마쳤다는 뜻은 아닙니다. 원문 검토 입력을 채운 뒤 다시 검사합니다.

선택한 WG에 적용할 때는 다음처럼 계획을 확인한 뒤 `--apply`를 붙입니다.

```bash
python3 scripts/common/ontology/load_feature_grounding.py --wg RAN1
python3 scripts/common/ontology/load_feature_grounding.py --wg RAN1 --apply
```

계획은 DB에 쓰지 않으며, 준비된 manifest가 있으면 원문과 대상 노드를 조회합니다.
검토 대기 상태에서는 `--apply`도 `mode: not_applied`로 반환합니다. 검토를 마친 실행은
`sourceValidatedAssertions`·`sourceFragmentsValidated`·`scopeExcludedAssertions`로
실제 검증·적용 범위를 확인합니다. 예시의 WG는 자신이 구축한 대상으로 바꿉니다.

공통 `build_feature_grounding.py`는 미리 지정된 자료·판본과 항목 순서를 사용하는 생성 도구입니다.
새 항목도 자동으로 생성하려면 이 도구의 자료·항목 매핑과 검증을 함께 확장합니다.
개인 단언은 위 빈 양식에서 준비하고 온톨로지 안내의 선택 WG 적재·처리 기록·CQ로 확인합니다.

용어만 조정할 때는 [수동 편집 설정](README.md), 새 클래스·속성·관계가 필요하면
[온톨로지 확장 예시](../../docs/common/process/internal_ontology_guide.md#사용자-속성관계-확장하기),
새 분석·스킬로 연결할 때는 [에이전트 작업 안내](../../docs/common/process/internal_agent_workflow.md#7-제공된-예시에서-자신의-기능으로-발전시킨다)를 따릅니다.
"""
    # Windows Git checkouts must keep Bash/Python/config text in LF form.
    attributes = "* text=auto eol=lf\n"
    tr_contract = """# TR 원문 근거와 주장 기록

이 문서는 새 PC에서 TR 영향 관계를 구축할 때 적용하는 운영 기준이다. 사용자가 내려받은 원문과 검토 입력을 기준으로 주장을 검증하고, 출처와 판정 범위를 함께 보존한다.

## 주장과 검증된 관계

- `TRImpact`는 원래 주장을 보존한다. `NoChange`도 주장 기록에 포함하며, 보고서의 `Completed` 상태와 TS 반영 여부는 별도로 확인한다.
- `EvidenceAssertion`과 `EvidenceFragment`는 판정 방법, 원문 위치·SHA256·인용을 연결한다. 실제 원문과 검토 입력은 각 PC에서 준비한다.
- `source_verified`인 `NewTS`·`NewSection`·`ExtendSection`만 `impactsSpec`·`impactsSection` 및 역관계를 생성한다. 후보는 `candidateImpactsSpec`·`candidateImpactsSection`으로 구분한다.
- `impactType`은 원래 제안 종류이고 `verifiedImpactScope`는 근거가 지지하는 범위다. 새 규격·새 절·기존 절 변경은 각각 `new_specification`·`new_section`·`existing_section_change`로 구분한다. 정의·분석 재사용은 해당 근거 범위로 조회한다.
- `NoChange` 검증에는 변경이 없음을 뒷받침하는 명시적 근거 또는 명시된 규칙과 완결된 범위 근거, 판정 범위·검토 방법이 필요하다. 검증 범위는 `explicit_no_change`다.
- `scopeAssessment`에는 작업 범위·설명·현재 원문 근거를 연결한다. `pending`·`rejected`에 검증 범위를 자동으로 채우지 않는다.
- 논의·권고 근거는 `discussesSpec`·`recommendsChangeToSpec`으로 구분한다. 실제 반영 관계로 승격할 때는 해당 반영을 지지하는 원문을 확인한다.

## 입력과 갱신

WG별 입력은 `ontology/input/tsg/RAN/formal/TR/{WG}/tr_impact_evidence.json`이다. [빈 신원 판정 양식](../../../../ontology/config/tr_source_identity_resolutions.example.json)과 [설치 안내](../../../common/process/internal_install_guide.md)를 따라 자신의 원문 SHA와 공식 자료를 대조한 검토 입력을 준비한다.

생성·적재 때 현재 원문 바이트의 SHA256과 인용을 다시 확인한다. 원문이 바뀌면 새 의미 판정이 필요하다. 원문에서 추가 발견한 주장(source-discovery)은 실제 발견 기록과 입력 행의 주장 식별자(claim identity)가 일치해야 한다. 원래 입력 주장과 추가 발견 주장의 대상 수(분모)를 따로 기록한다. `Agreed CR` 판정은 해당 문서를 승인한 회의록 처분의 `approvalEvidence`를 요구한다.

`reconcile_tr_impact_evidence.py`와 `reconcile_tr_source_identity.py`는 기본 읽기 전용이다. `--apply`는 변경 전 노드·관계·벡터 payload와 필요한 전체 벡터를 새 복구 기록에 보존하고, 상태가 바뀌지 않았는지 확인한 뒤 반영한다. [갱신 안내](../../../common/process/internal_update_guide.md)에 따라 선택 범위의 결과와 검증 기록을 남긴다.
"""
    collection_scope = """# 데이터 수집 범위 선택

각 사용자는 첫 질문·결과에 필요한 자료 종류·규격·Release 또는 회의·기간과 자원 한도를 정한다. WG는 관심 분야이며 실제 다운로드 목록과 구분한다. 현재 자료로 가능한 작업부터 시작하고, 추가 자료는 지원되는 작은 업무 구축을 우선 검토한다. 선택한 자료와 실제 처리 목록을 실행 기록에 남기고, 그 범위에서 KG·Vector DB·검색을 검증한다.

`--build-mode full`의 회의 조건은 회의 문서·TDoc 및 그 파생 산출물에 적용하고, TS·TR·CR·메일은 선택 WG의 해당 자료 유형 전체를 처리한다.

`--build-mode bounded`는 RAN1~5의 선택 TS/TR·TDoc·최종 회의록·CR·이메일을 수집·파싱·적재·검증하며, 선택 조건과 실제 파일 SHA를 함께 고정한다. TS/TR은 각 WG를 `--scope`로 명시하고 `--document WG:종류:규격:Release`로 선택한다. 여러 WG의 TS·TR을 함께 고를 수 있으며 WG·자료 종류·규격마다 Release 한 개를 정한다. 같은 종류와 Release를 사용할 때는 기존 `--data-kind TS` 또는 `--data-kind TR`에 `--spec WG:번호`·`--release N`을 함께 지정한다. `--document`와 `--spec`·`--release`는 별도 선택 방식이다. 선택 TR은 검증한 원문에서 제목·Release 등의 문서 KG와 본문 VDB를 구축한다. 본문 청크에는 기존 파서가 읽는 절 텍스트·표 셀·캡션·수식의 선형 텍스트를 담고, 그림 내용은 원문의 이미지와 대조한다. 영향·WorkItem·결정 판정은 전체 경로의 별도 근거·승인 절차를 따른다.

회의 TDoc는 TS/TR과 별도 실행에서 `--data-kind tdoc`와 번호 범위 또는 정확한 회의 폴더를 명시한다. 같은 번호의 bis·전자회의가 포함될 수 있으므로 `-e`·`_e`·bis를 포함한 실제 폴더 이름을 미리보기에서 확인한다. 다른 회의·규격의 참조 원문은 별도 수집 범위로 정한다.

최종 회의록은 별도 실행에서 `--data-kind meetings`와 회의 조건을 사용한다. 공식 목록 메타데이터와 회의록 결정을 구축하며 TDoc 본문은 별도 선택 자료다. CR은 `--cr-pack WG:Release:공식ZIP_URL`, 이메일은 `--mail-message WG:archive_code:msg_id`를 사용한다. CR 문서·본문과 메일 독립 그래프·본문은 각각 선택 범위의 검사로 확인한다. TS 절 수정·메일 교차 문서 연결·전체 CQ는 필요한 선행 입력을 갖춰 검증한다. TDoc·회의록·CR·이메일은 종류별로 새 소스·데이터와 빈 DB 환경에 구축한다.

신규 전체 구축은 실제 수집 규모를 검토한 뒤 `--build-mode full`로 명시적으로 선택한다. 고정 회의·TDoc·메일의 소량 검증은 임의 기간의 제한 업무 구축과 구분한다. 작은 범위가 지원되지 않을 때에는 범위 축소·기존 자료 활용·필요한 구현을 검토한다. 기존 실행은 저장 범위를 유지해 재개하고, 추가 범위는 별도로 계획한다.

설치 전 `--preview`로 선택 범위·현재 자원을 확인하고 같은 선택의 `--plan`으로 환경과 초기 입력을 준비한다. `--min-free-gb`·`--max-new-gb`·`--min-memory-gb`는 실행의 여유와 사용 증가 한도다. 범위 예시와 새 소스 사본·별도 빈 DB의 준비는 [설치 안내](../../../common/process/internal_install_guide.md#52-실제-업무용-구축-범위를-선택한다)를 따른다.

| 자료 | 구축 경로 | 갱신 경로 |
| --- | --- | --- |
| RAN1~RAN5 선택 TS/TR | bounded 규격 전용 경로의 원문·KG·VDB | 새 규격·Release는 새 소스·데이터와 독립 DB에 구축 |
| RAN1~RAN5 선택 회의 TDoc | bounded 회의 전용 경로의 Phase-0·1·6 | 완료한 TDoc 구축에는 갱신 안내의 전용 회의 추가 실행기 |
| RAN1~RAN5 선택 최종 회의록 | bounded 회의록 경로의 목록 메타데이터·결정 KG·VDB | 추가 회의는 새 소스·데이터와 독립 DB에 구축 |
| RAN1~RAN5 선택 CR 팩 | bounded CR 경로의 WG·Release별 문서·본문 KG·VDB | 추가 팩은 새 소스·데이터와 독립 DB에 구축 |
| RAN1~RAN5 선택 메일 메시지 | bounded 메일 경로의 독립 메일 KG·본문 VDB | 추가 메시지는 새 소스·데이터와 독립 DB에 구축 |
| 전체 경로의 RAN1~RAN5 회의 기고문·회의록 | Phase-0·1·2·6 | 새 회의는 Phase-10 |
| 전체 경로의 TS·CR·TR | Phase-3~9의 자료별 경로 | 판본 갱신은 Phase-11 |
| 이메일 | 이메일 수집·메시지·스레드·연결·벡터 검색 경로 | 공식 회의 경로와 별도로 갱신 |

먼저 [설치 안내](../../../common/process/internal_install_guide.md)의 대표 자료로 소량 구축을 확인하고, 실제 업무 범위를 선택해 별도 빈 DB에 구축한다. 기존 개발 PC의 수집량이나 과거 수집 제외 결정은 새 PC의 완료 상태를 대신하지 않는다.

TSG_RAN의 TR 처리 경로와 WG·자료 종류별 개발 범위는 [구성 안내](../../../common/process/internal_components.md)에서 구분한다. CA 같은 주제는 사용할 자료·WG·판본을 에이전트와 정하고, 새 자료 유형이 필요하면 수집·파싱·스키마·검색·검증을 함께 확장한다. [에이전트 작업 안내](../../../common/process/internal_agent_workflow.md)와 [온톨로지 안내](../../../common/process/internal_ontology_guide.md)를 따른다.

추출·재임베딩은 [추출 정책](extraction_policy.md)과 [재임베딩 정책](reembedding_policy.md)을 적용한다. 수집 범위를 바꾸면 선택 목록·설정·관련 문서와 검증 범위도 함께 갱신한다.
"""
    return {GENERATED_SOURCE_CONTEXT_PLAN: empty_source_context_plan_bytes(),
            **{Path(name).with_suffix(".example.json").as_posix(): json.dumps(value, ensure_ascii=False, indent=2) + "\n"
               for name, value in LOCAL_REVIEW_TEMPLATES.items()},
            REPOSITORY_READMES[0]: note_en, REPOSITORY_READMES[1]: note_ko,
            "docs/README.md": docs, ".gitignore": ignore,
            "docs/tsg/build/standards/tr_source_evidence_contract.md": tr_contract,
            "docs/tsg/build/standards/data_collection_scope.md": collection_scope,
            ".gitattributes": attributes,
            "scripts/capability/feature-planning/README.md": feature_tools,
            "scripts/tsg/RAN/domain-vocab/README.md": domain_tools,
            "ontology/config/README.md": config_index,
            "ontology/config/FEATURE_CATALOG_README.md": feature_index,
            "scripts/common/data-integrity/README.md": integrity_tools,
            "CLAUDE.md": """# SPECTRA — Claude Code 시작

공통 실행 규칙의 정본은 [AGENTS.md](AGENTS.md)입니다.
아래 import로 같은 규칙을 가져옵니다. 규칙 변경은 정본의 생성 템플릿에 반영합니다.

@AGENTS.md
""",
            "AGENTS.md": agent,
            "docs/capability/answer/cases/README.md": cases,
            "docs/capability/answer/cases/sr_standards_board/PROMPT_TEMPLATE_fresh_session.md": template}


def distribution_document_links(text: str):
    """Yield real inline Markdown links, keeping code examples outside the scan."""
    fence = None
    offset = 0
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = (token[0], len(token))
            elif token[0] == fence[0] and len(token) >= fence[1]:
                fence = None
        elif fence is None:
            masked = re.sub(r"(`+).*?\1", lambda match: " " * len(match.group()), line)
            for match in MARKDOWN_LINK.finditer(masked):
                label = line[match.start() + 1:line.index("](", match.start())]
                value = match.group(1).strip()
                if value.startswith("<") and ">" in value:
                    value = value[1:value.index(">")]
                else:
                    value = re.split(r'\s+["\']', value, maxsplit=1)[0]
                if value.startswith("#") or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value):
                    continue
                value = unquote(value.split("#", 1)[0])
                if value:
                    begin = match.start() - (match.start() > 0 and line[match.start() - 1] == "!")
                    yield offset + begin, offset + match.end(), label, value, number
        offset += len(line)


def project_distribution_document_links(output: Path) -> dict:
    """Project only explicit distribution exclusions; report every unknown missing link.

    Developer Markdown stays byte-for-byte intact. Missing historical references become
    named paths, while replacement links identify their actual distribution contract.
    """
    output = output.resolve()
    changes, diagnostics = [], []
    checked = 0
    reasons = Counter()
    replacements = {
        'docs/tsg/RAN/email/RAN1/phase-1/step1_execution.md':
            ('docs/tsg/RAN/email/RAN1/phase-1/design-spec/email_ontology_specs(Email_thread).md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-1/step1_spec_verification.md':
            ('docs/tsg/RAN/email/RAN1/phase-1/design-spec/email_ontology_specs(Email_thread).md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-2/step2_execution.md':
            ('docs/tsg/RAN/email/RAN1/phase-2/design-spec/email_vdb_specs.md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-2/step2_spec_verification.md':
            ('docs/tsg/RAN/email/RAN1/phase-2/design-spec/email_vdb_specs.md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-3/step3_s0_prestudy.md':
            ('docs/tsg/RAN/email/RAN1/phase-3/design-spec/hard_anchor_spec.md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-3/step3_spec_verification.md':
            ('docs/tsg/RAN/email/RAN1/phase-3/design-spec/hard_anchor_spec.md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-4/step4_s0_prestudy.md':
            ('docs/tsg/RAN/email/RAN1/phase-4/design-spec/anchor_health_spec.md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-4/step4_spec_verification.md':
            ('docs/tsg/RAN/email/RAN1/phase-4/design-spec/anchor_health_spec.md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-5/step5_s0_prestudy.md':
            ('docs/tsg/RAN/email/RAN1/phase-5/design-spec/anchor_injection_spec.md', "현재 이메일 설계·CQ 계약"),
        'docs/tsg/RAN/email/RAN1/phase-5/step5_spec_verification.md':
            ('docs/tsg/RAN/email/RAN1/phase-5/design-spec/anchor_injection_spec.md', "현재 이메일 설계·CQ 계약"),
        "scripts/common/corpus-collection/docs/data-status-report.md":
            ("scripts/common/corpus-collection/docs/cleanup-guide.md", "현재 수집 범위 검증"),
        "scripts/common/corpus-collection/docs/survey-report.md":
            ("scripts/common/corpus-collection/docs/cleanup-guide.md", "현재 수집·검증 절차"),
        "scripts/common/corpus-collection/docs/changelog.md":
            ("scripts/common/corpus-collection/docs/cleanup-guide.md", "현재 수집·검증 절차"),
        "docs/common/process/implementation_process.md":
            ("docs/common/process/spectra_operations_rulebook.md", "배포 운영 규칙"),
        "docs/tsg/RAN/formal/RAN5/phase-4/step2_neo4j_loading.md":
            ("scripts/tsg/RAN/formal/RAN5/phase-4/neo4j/01_load_cr_ontology.py", "CR 속성 확장 구현"),
    }
    for path in sorted(output.rglob("*.md")):
        relative = path.relative_to(output).as_posix()
        if not safe_source_path(output, path):
            diagnostics.append({"path": relative, "line": 0, "kind": "unsafe_distribution_document", "severity": "error"})
            continue
        original_bytes = path.read_bytes()
        original = original_bytes.decode("utf-8")
        edits = []
        for start, end, label, value, line in distribution_document_links(original):
            checked += 1
            target = (path.parent / value).resolve()
            if not target.is_relative_to(output):
                diagnostics.append({"path": relative, "line": line, "kind": "outside_distribution_document_link", "severity": "error"})
                continue
            if target.exists():
                continue
            missing = target.relative_to(output).as_posix()
            replacement = replacements.get(missing)
            ts_design = re.fullmatch(r"docs/tsg/RAN/formal/RAN[1-5]/phase-3/design-spec/tdoc_ontology_specs\(TS\)\.md", missing)
            if ts_design:
                replacement = ("docs/common/process/internal_ontology_guide.md", "배포용 온톨로지 구축 안내")
            if replacement and (output / replacement[0]).is_file():
                destination = Path(os.path.relpath(output / replacement[0], path.parent)).as_posix()
                rendered = f"[{label} — {replacement[1]}]({destination})"
                if ts_design:
                    schema = output / "ontology/schema/tdoc-ontology.ttl"
                    if not schema.is_file():
                        diagnostics.append({"path": relative, "line": line, "kind": "missing_distribution_schema_link", "dependency": "ontology/schema/tdoc-ontology.ttl", "severity": "error"})
                        continue
                    rendered += f" ([정형 스키마]({Path(os.path.relpath(schema, path.parent)).as_posix()}))"
                reason = "supported_distribution_replacement"
            else:
                parts = PurePosixPath(missing).parts
                historical = any(part in {"publication", "cases", "cycles", "evaluation", "evaluations"} for part in parts)
                future = missing.startswith(GENERATED_ROOTS) and missing != "ontology/input/README.md"
                named_history = (missing.startswith(("docs/common/improvement-plans/", "docs/tsg/build/improvement-plans/"))
                                 or missing in {"docs/common/improvement-plans", "docs/tsg/build/improvement-plans"}
                                 or (missing.startswith("docs/common/baselines/") and target.name.startswith("baseline_snapshot_"))
                                 or bool(re.fullmatch(r"step\d+(?:_s\d+)?_measured_results\.md", target.name))
                                 or (missing.startswith("docs/tsg/RAN/email/references/") and target.suffix.lower() == ".pdf"))
                unsupported = bool(re.match(r"docs/tsg/RAN/email/RAN[1-5]/phase-[67](?:/|$)", missing))
                if not (historical or future or named_history or unsupported):
                    diagnostics.append({"path": relative, "line": line, "kind": "missing_distribution_document_link", "dependency": missing, "severity": "error"})
                    continue
                reason = "runtime_generated_path" if future else "outside_distribution_scope" if unsupported else "excluded_historical_reference"
                note = "실행 후 생성·배포 제외" if future else "현 배포 범위 밖 문서" if unsupported else "개발 원본의 역사·참고 자료, 배포 제외"
                rendered = f"{label} ({note}: `{missing}`)"
            reasons[reason] += 1
            edits.append((start, end, rendered))
        if edits:
            text = original
            for start, end, replacement in reversed(edits):
                text = text[:start] + replacement + text[end:]
            path.write_text(text, encoding="utf-8")
            raw = path.read_bytes()
            changes.append({"path": relative, "source_sha256": hashlib.sha256(original_bytes).hexdigest(),
                            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "changed_links": len(edits)})
    return {"schema": 1, "kind": "distribution_document_link_projection", "checked_local_links": checked,
            "changed_links": sum(reasons.values()), "reasons": dict(reasons), "projected_files": changes,
            "diagnostics": diagnostics, "developer_documents_modified": False,
            "scope": "inline local links outside code fences/backticks; fragments are preserved for existing targets, not validated as headings"}


def canonical_agent_rule_references(text: str) -> str:
    """배포본에 실제 있는 실행 규칙의 절 참조를 AGENTS 정본으로 연결한다."""
    section = r"§(?:0\.[01245678]|1\.[123]|2\.[123]|3\.[17]|5\.[1-6])(?![0-9.])"
    # 절 번호가 링크 라벨 안에 있거나 링크 뒤에 오는 두 표기를 처리한다.
    text = re.sub(
        r"\[CLAUDE\.md([^\]\n]*" + section + r"[^\]\n]*)\]\(([^)\n]*)CLAUDE\.md(#[^)\n]*)?\)",
        lambda m: '[AGENTS.md' + m[1] + '](' + m[2] + 'AGENTS.md' + (m[3] or '') + ')', text)
    text = re.sub(
        r"\[CLAUDE\.md\]\(([^)\n]*)CLAUDE\.md(#[^)\n]*)?\)(\s*" + section + r")",
        lambda m: '[AGENTS.md](' + m[1] + 'AGENTS.md' + (m[2] or '') + ')' + m[3], text)
    text = re.sub(r"CLAUDE\.md(?=`?\s*(?:\*\*)?" + section + r")", "AGENTS.md", text)
    # 검사 보완은 원인 수정 규칙이고, §0.5는 근거 기반 판단 규칙이다.
    text = text.replace('게이트를 함께 건다 (AGENTS.md §0.5)', '게이트를 함께 건다 (AGENTS.md §0.0)')
    return text.replace('게이트는 항상 짝으로 바꾼다 (AGENTS.md §0.5)',
                        '게이트는 항상 짝으로 바꾼다 (AGENTS.md §0.0)')


def project_distribution_operational_references(output: Path) -> dict:
    """Close live agent instructions over shipped contracts, preserving research history.

    These are explicit operative pointers, not a blanket removal of memory names:
    historical lesson attribution and model-memory prohibitions remain intact.
    The development documents are never edited by this distribution projection.
    """
    output = output.resolve()
    prompt = "`scripts/capability/answer/answer_pipeline/system_prompt.md`"
    lessons = "`docs/capability/answer/flywheel/lessons/taxonomy.yaml`"
    rulebook = "`docs/common/process/spectra_operations_rulebook.md`"
    replacements = {
        'docs/capability/feature-planning/flywheel/process/improvement_loop.md': (
            ('트랙 공통 규칙은 CLAUDE.md §0 이 정본', '트랙 공통 규칙은 AGENTS.md §0 이 정본'),
        ),
        'scripts/common/corpus-collection/docs/emails.md': ((
            '- **본문 추출**: LISTSERV A3 응답은 HTML 래퍼 → `<pre>` 태그에서 실제 텍스트 추출',
            '- **본문 추출**: LISTSERV A3 응답은 HTML 래퍼 → `<pre>` 태그에서 실제 텍스트 추출\n\n본문 A3 응답은 HTML로 제공되므로 URL의 `E=base64`·`E=quoted-printable` 값만 보고 응답에 전송 디코딩을 다시 적용하지 않습니다. 현재 수집기의 `decode_body()`처럼 응답의 문자 인코딩을 적용하고 `<pre>`·`<body>`에서 본문을 추출하며, 깨짐이 있으면 원 응답과 추출 결과를 대조합니다.\n'),),
        'scripts/common/README.md': (
            ('| `migration/` | 인코더의 토큰 한도로 기존 청크를 재분할하는 `split_chunks_to_encoder_budget.py`를 둔다. 데이터에 직접 쓰는 도구이므로 기본은 예행이며 실제 적용에는 별도 백업을 요구한다. |\n',
             ''),
            ('- 저장소 **밖** 독자를 위한 산출물 생성 도구 → `scripts/publication/` (논문 `paper/` 포함)\n',
             ''),
            ('이 자리에는 수집 PC의 `data/`·`logs/`가 없으며 실제 수집 상태와 cron 등록 여부는 확인하지 않았다.',
             '원문·로그·예약 실행은 각 PC에서 설정합니다.'),
            ('## D. 한 번 쓰고 끝나는 것처럼 보이지만 다시 쓰는 도구',
             '## D. 실행 환경 관리'),
            ('`cq/data-quality` · `cq/workflow` · `infra/` · `migration/` ·',
             '`cq/data-quality` · `cq/workflow` · `infra/` ·'),
        ),
        'scripts/common/common/README.md': (
            ('파일을 정리할 때는 `scripts/`와 `release_package/`의\n전체 Python 파일에서 직접 import와 `common.X` 형태를 함께 확인한다.',
             '파일을 정리할 때는 `scripts/`의 전체 Python 파일에서 직접 import와 `common.X` 형태를 함께 확인한다.'),
            ('- 기존 청크를 인코더의 토큰 한도로 다시 나누는 데이터 이행 도구는\n  `../migration/split_chunks_to_encoder_budget.py`에 둔다. 도구별 보존 이유는\n  [공용 도구 목록](../README.md#d-한-번-쓰고-끝나는-것처럼-보이지만-다시-쓰는-도구)에 있다.\n',
             ''),
        ),
        'scripts/common/corpus-collection/README.md': (
            ('- [docs/changelog.md](docs/changelog.md) — 변경 이력\n', ''),
            ('# 과거 수집 현황 기록\ncat docs/data-status-report.md',
             '# 수집 검증 방법\ncat docs/cleanup-guide.md'),
            ('이 디렉토리에는 수집 PC의 `data/`와 `logs/`가 없습니다. 아래 현황 문서의 수치는 과거 기록이며, 현재 FTP·포털 및 수집 PC와 대조한 결과가 아닙니다.',
             '수집 PC의 `data/`와 `logs/`는 각 PC에서 생성합니다. 현재 현황은 선택한 WG·자료 범위에 검증 도구를 실행한 결과로 확인합니다.'),
            ('**수치는 [docs/data-status-report.md](docs/data-status-report.md) 한 곳에만 적는다**(이 README 에는 다시\n적지 않는다).',
             '수집 수량과 검증 결과는 대상 WG·자료 범위·실행 시점과 함께 각 PC의 로컬 기록에 남깁니다.'),
            ('- [docs/data-status-report.md](docs/data-status-report.md) — 과거 수집 현황 기록\n',
             ''),
        ),
        'scripts/common/corpus-collection/docs/README.md': (
            ('| 변경 이력 | [changelog.md](changelog.md) |\n', ''),
            ('| 과거 수집 현황 기록 | [data-status-report.md](data-status-report.md) |\n',
             ''),
            ('| 과거 데이터 조사 기록 | [survey-report.md](survey-report.md) |\n',
             ''),
            ('현황과 조사 문서는 각 기록 시점의 수집 범위·용량·검증 결과를 담고 있습니다. 현재 환경의 수집 현황은 검증 도구로 확인합니다.\n\n**수치는 [data-status-report.md](data-status-report.md) 에만 적는다.** 예전에 여러 문서에 같은 수치를 적었다가\n일부만 갱신돼 서로 맞지 않게 된 적이 있어서, 이 README 에는 수치를 적지 않는다. 데이터 종류는 이메일(메시지 ·\n첨부) · 회의 ZIP · Specs release 별 최종본 · CR ZIP 이고, RAN WG 와 본회의가 대상이다.',
             '현재 환경의 현황은 선택한 WG·자료 범위에 검증 도구를 실행해 확인합니다. 수량·검증 결과와 실행 시점은 각 PC의 로컬 기록에 남깁니다. 데이터 종류는 이메일(메시지·첨부), 회의 ZIP, Specs release별 최종본, CR ZIP이며 RAN WG와 본회의가 대상입니다.'),
            ('수치는 [data-status-report.md](data-status-report.md) 에만 적는다.',
             '수치는 선택한 WG·자료 범위·실행 시점별로 각 PC의 로컬 검증 기록에 남깁니다.'),
        ),
        "docs/capability/answer/README.md": (
            ("보존된 평가·답변의 산술 정정과 현행 재사용 기준은\n"
             "[`근거 기록의 현행 적용 안내`](standards/evidence_followup.md)를 함께 확인합니다.",
             "기존 답변의 유지보수와 조건 진단은\n"
             "[사용자 매뉴얼 6.1절](../../common/process/internal_user_manual.md#evidence-workflows)의\n"
             "원문 연결·검토·개정 절차를 따릅니다."),
        ),
        "docs/common/process/spectra_operations_rulebook.md": (
            ("`docs/capability/answer/flywheel/lessons/taxonomy.yaml` R36~R41과\nmemory `feedback_unworked_corner_root_overclaim`을 함께 읽습니다.",
             "`docs/capability/answer/flywheel/lessons/taxonomy.yaml` R36~R41을 함께 읽습니다."),
            ("WG 완료 후 다음 WG·논문·특허 작업을 시작하기 전에는",
             "WG 전체 구축의 완료를 선언하기 전에는"),
            (" + memory `feedback_unworked_corner_root_overclaim`(답변·audit 시 로드)",
             "(답변·audit 시 두 파일의 해당 절을 로드)"),
            ("R36~R41과\nmemory `feedback_unworked_corner_root_overclaim`을 함께 읽는다.",
             "R36~R41을 함께 읽는다."),
            ("(WG 완료 후 필수, 다음 WG/논문/특허 전)",
             "(WG 전체 구축 완료를 선언하기 전 필수; 선택 범위의 인수는 실행 계획에 명시한 범위로 기록)"),
            ("영향 spec docs+Phase README+CLAUDE.md+`implementation_process.md` 동시",
             "영향 spec docs+Phase README+CLAUDE.md+`docs/common/process/internal_ontology_guide.md` 및 로컬 변경·검증 기록 동시"),
            ("**적재 현황 실측 표·핵심 IE PASS 목록·v2 상세 = `implementation_process.md`/lessons + memory(`project_spectra_system_2026-05-14` 등) 정본**",
             "**현재 PC의 적재 현황 실측 표·핵심 IE PASS 목록 = 해당 실행의 로컬 변경·검증 기록 정본; 설계·교훈은 `docs/common/process/internal_ontology_guide.md`와 `docs/capability/answer/flywheel/lessons/` 참조**"),
            ("(memory `feedback_domain_vocab_mandatory`)",
             f"(운영 정본: {prompt} Rule 21·22 및 위 통합 정책)"),
        ),
        "scripts/capability/answer/answer_pipeline/system_prompt.md": (
            ("see `feedback_domain_vocab_mandatory`.",
             "see the Domain vocabulary consultation discipline and rules 21/22 below."),
            ("(SoT: memory `feedback_domain_vocab_mandatory`; 사례는 lessons store.)",
             "(운영 정본: 본 절과 Rule 21·22; 사례는 `docs/capability/answer/flywheel/lessons/`.)"),
        ),
        "docs/capability/answer/flywheel/README.md": (
            ("- `docs/common/process/implementation_process.md` — 교훈 65~72 · 74 (cycle-01~02 에서 쌓인 교훈). 교훈 번호를 어떻게 나눴는지는 같은 문서의 「번호 분기 주석」에 있습니다",
             f"- {rulebook} §4.4와 `docs/capability/answer/flywheel/lessons/` — 배포 운영 규칙과 교훈 정본. 개발 공정의 과거 실측 기록은 각 PC의 구축 결과와 구분합니다"),
            ("**memory** (계속 적용되는 규칙):\n- `critical_llm_via_claude_not_openrouter` — LLM 작업은 Claude 세션이 직접 합니다\n- `feedback_domain_vocab_mandatory` — 도메인 어휘 4층 사용 의무\n- `feedback_accuracy_denominator_inflation` — 자기 평가는 정답 기준이 아닙니다\n- `feedback_verify_validation_data` — LLM 이 한 번 판정한 결과를 정답으로 가정하지 않습니다",
             f"**계속 적용되는 운영 규칙**:\n- `CLAUDE.md` §1.2 — 회사 승인 에이전트가 LLM 작업을 수행하고 임베딩은 로컬 모델을 사용합니다\n- {prompt} Rule 21·22와 {rulebook} §4.3 — 도메인 어휘 4층 사용 의무\n- {lessons}과 `process/flywheel-process.md` — 자기 평가는 정답 기준이 아니며 LLM 한 번의 판정을 정답으로 가정하지 않습니다"),
        ),
        "docs/capability/answer/flywheel/process/flywheel-process.md": (
            ("`implementation_process.md` 교훈", "`docs/capability/answer/flywheel/lessons/` 교훈과 로컬 변경·검증 기록"),
            ("## 5. 관련 문서 · memory", "## 5. 관련 운영 문서"),
            ("[implementation_process.md](../../../../common/process/implementation_process.md) — 구축 공정 교훈",
             "[운영 규칙서](../../../../common/process/spectra_operations_rulebook.md) — 구축·답변 공정 규칙"),
            ("[implementation_process.md — 배포 운영 규칙](../../../../common/process/spectra_operations_rulebook.md) — 구축 공정 교훈",
             "[운영 규칙서](../../../../common/process/spectra_operations_rulebook.md) — 구축·답변 공정 규칙"),
            (" · `critical_llm_via_claude_not_openrouter` (LLM 작업은 Claude 세션)", ""),
            ("- memory: `feedback_domain_vocab_mandatory` (도메인 어휘 활용) · `feedback_local_embedding_only` (임베딩은 로컬) · `feedback_accuracy_denominator_inflation` (자기 평가는 정답이 아니다) · `feedback_verify_validation_data` (LLM 한 번의 판정을 정답으로 두지 않는다)",
             f"- `CLAUDE.md` §1.2와 {prompt} Rule 21·22: 회사 승인 에이전트·로컬 임베딩·도메인 어휘 활용. 자기 평가와 LLM 한 번의 판정은 정답 기준으로 두지 않으며 독립 검토·회귀 근거는 {lessons} 및 이 공정의 검증 단계에 연결합니다"),
        ),
        "docs/tsg/RAN/domain-vocab/integration_policy.md": (
            ("# Domain Vocab Integration Policy (4-layer)\n\n> SoT",
             "# Domain Vocab Integration Policy (4-layer)\n\n아래 상태·수치는 개발 기준선의 기록입니다. 현재 PC에서 ‘vocab 활용’ 완료를 선언할 때는 구축한 WG·사전과 실제 검색 입력을 대상으로 같은 4층 계약을 검증하고 로컬 실행 기록에 결과를 남깁니다.\n\n> SoT"),
            ("> root cause: Q1 표준 엔지니어 피드백 6 결함 중 4 결함 = \"domain vocab 미활용\" (메모리 `feedback_domain_vocab_mandatory`).",
             "> 도메인 어휘의 코드 호출·검색 문맥 전달·답변 적용·사전 매핑을 함께 검증하는 운영 계약입니다."),
            ("- 매핑 spec · 사용법: `domain_mapping_spec.md` (§7, 본 폴더)",
             "- 사전 재생성·검증: `scripts/tsg/RAN/domain-vocab/README.md`; 설정 파일: `ontology/config/README.md`"),
            ("- 메모리: `feedback_domain_vocab_mandatory`",
             f"- 답변 적용 정본: {prompt}의 Domain vocabulary consultation discipline 및 Rule 21·22"),
        ),
        "docs/capability/answer/standards/english_canonical_retrieval.md": (
            ("  메모리 `feedback_domain_vocab_mandatory`\n- 메모리: `lesson_cross_lingual_matcher_korean_activator`,\n  `feedback_fixes_must_generalize`, `critical_llm_via_claude_not_openrouter`",
             f"  {prompt} Rule 21·22\n- 에이전트·로컬 임베딩 정책: `CLAUDE.md` §1.2. 영어 검색 정규화·한국어 activator·RAW 검증 구분은 이 문서와 {prompt} §0.4 item 0의 계약을 따릅니다"),
        ),
    }
    replacements["docs/common/baselines/README.md"] = (
        ('본문 누락 원인·복구 절차·재발 방지 조건은\n[구현 프로세스](../process/implementation_process.md)의 교훈 61에서 관리한다.', '현재 구축의 Phase 완료 검증과 재임베딩 절차는\n[운영 규칙서](../process/spectra_operations_rulebook.md)의 §3.5·§3.6을 따릅니다.'),
        ('본문 누락 원인·복구 절차·재발 방지 조건은\n[구현 프로세스 — 배포 운영 규칙](../process/spectra_operations_rulebook.md)의 교훈 61에서 관리한다.', '현재 구축의 Phase 완료 검증과 재임베딩 절차는\n[운영 규칙서](../process/spectra_operations_rulebook.md)의 §3.5·§3.6을 따릅니다.'),
    )
    changes = []
    for relative, pairs in replacements.items():
        path = output / relative
        if not path.exists():
            continue
        if not safe_source_path(output, path):
            raise ValueError("unsafe_operational_reference_projection_source")
        original = path.read_bytes()
        text = original.decode("utf-8")
        count = 0
        for before, after in pairs:
            if after and before in after:
                # 이미 추가한 설명은 유지하고, 아직 변환하지 않은 구간만 처리한다.
                segments = text.split(after)
                count += sum(segment.count(before) for segment in segments)
                text = after.join(segment.replace(before, after) for segment in segments)
            else:
                count += text.count(before)
                text = text.replace(before, after)
        if text.encode("utf-8") != original:
            path.write_text(text, encoding="utf-8")
            raw = path.read_bytes()
            changes.append({"path": relative, "source_sha256": hashlib.sha256(original).hexdigest(),
                            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                            "changed_references": count})
    for path in sorted(output.rglob('*.md')):
        # 이미 정리한 과거 사이클의 기록은 당시 참조를 그대로 보존한다.
        if 'cycles' in path.relative_to(output).parts:
            continue
        if not safe_source_path(output, path):
            raise ValueError('unsafe_operational_reference_projection_source')
        original = path.read_bytes()
        projected = canonical_agent_rule_references(original.decode('utf-8')).encode('utf-8')
        if projected == original:
            continue
        path.write_bytes(projected)
        relative = path.relative_to(output).as_posix()
        row = next((item for item in changes if item['path'] == relative), None)
        if row is None:
            row = dict(path=relative, source_sha256=hashlib.sha256(original).hexdigest(),
                       changed_references=0)
            changes.append(row)
        row.update(sha256=hashlib.sha256(projected).hexdigest(), bytes=len(projected))
        row['changed_references'] += original.count(b'CLAUDE.md') - projected.count(b'CLAUDE.md')
    return {"schema": 1, "kind": "distribution_operational_reference_projection",
            "projected_files": changes, "developer_documents_modified": False,
            "scope": "explicit live instructions only; historical memory attributions and all doctrine gates retained"}


def validate_reviewed_content_policy(policy: dict) -> dict:
    """Validate the declarative policy before reading or transforming its targets."""
    try:
        if not isinstance(policy, dict) or policy.get("schema") != 1 or not isinstance(policy["files"], list):
            raise ValueError
        paths = set()
        for entry in policy["files"]:
            name = entry["path"]
            path = PurePosixPath(name)
            if not isinstance(name, str) or not name or path.as_posix() != name or path.is_absolute() or ".." in path.parts or name in paths:
                raise ValueError
            paths.add(name)
            for key in ("input_sha256", "output_sha256"):
                if not re.fullmatch(r"[a-f0-9]{64}", entry[key]):
                    raise ValueError
            if not isinstance(entry["rules"], list) or not isinstance(entry.get("fingerprints", []), list):
                raise ValueError
            for rule in [*entry["rules"], *entry.get("fingerprints", [])]:
                if type(rule["line_count"]) is not int or rule["line_count"] < 1 or not re.fullmatch(r"[a-f0-9]{64}", rule["sha256"]):
                    raise ValueError
            for rule in entry["rules"]:
                if type(rule["start_line"]) is not int or rule["start_line"] < 1 or not isinstance(rule["replacement"], str):
                    raise ValueError
                if "detect_reintroduction" in rule and type(rule["detect_reintroduction"]) is not bool:
                    raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("invalid_reviewed_content_policy") from None
    return policy


def reviewed_content_findings(path: str, raw: bytes, policy: dict) -> list[dict]:
    """Detect reviewed source excerpts by hash without storing their plaintext."""
    entry = next((item for item in policy.get("files", []) if item["path"] == path), None)
    if entry is None or hashlib.sha256(raw).hexdigest() == entry["output_sha256"]:
        return []
    lines = raw.replace(b"\r\n", b"\n").splitlines(keepends=True)
    findings = []
    for rule in [*entry["rules"], *entry.get("fingerprints", [])]:
        if not rule.get("detect_reintroduction", True):
            continue
        count = rule["line_count"]
        for start in range(len(lines) - count + 1):
            if hashlib.sha256(b"".join(lines[start:start + count])).hexdigest() == rule["sha256"]:
                findings.append({"line": start + 1, "kind": "unprojected_reviewed_content"})
    return findings


def project_reviewed_distribution_content(output: Path) -> list[dict]:
    """Apply reviewed replacements to privacy/link-projected bytes; reject drift."""
    policy_path = output / REVIEWED_CONTENT_POLICY
    if not policy_path.exists():
        return []
    if not safe_source_path(output, policy_path):
        raise ValueError("unsafe_reviewed_content_policy")
    policy = validate_reviewed_content_policy(json.loads(policy_path.read_text(encoding="utf-8")))
    changes = []
    # Validate every input and replacement before writing any file.
    for entry in policy["files"]:
        relative = PurePosixPath(entry["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("unsafe_reviewed_content_path")
        path = output / relative
        if not safe_source_path(output, path):
            raise ValueError("unsafe_reviewed_content_path")
        if not path.is_file():
            continue
        before = path.read_bytes()
        digest = hashlib.sha256(before).hexdigest()
        if digest == entry["output_sha256"]:
            continue
        if digest != entry["input_sha256"]:
            raise ValueError("reviewed_content_changed_requires_review:" + entry["path"])
        lines = before.splitlines(keepends=True)
        last_start = len(lines)
        for rule in sorted(entry["rules"], key=lambda item: item["start_line"], reverse=True):
            start, count = rule["start_line"] - 1, rule["line_count"]
            if start < 0 or count < 1 or start + count > last_start:
                raise ValueError("invalid_reviewed_content_range")
            old = b"".join(lines[start:start + count])
            if hashlib.sha256(old).hexdigest() != rule["sha256"]:
                raise ValueError("reviewed_content_block_changed")
            lines[start:start + count] = [rule["replacement"].encode("utf-8")]
            last_start = start
        after = b"".join(lines)
        if hashlib.sha256(after).hexdigest() != entry["output_sha256"]:
            raise ValueError("reviewed_content_replacement_mismatch")
        changes.append((path, before, after, len(entry["rules"])))
    result = []
    for path, before, after, count in changes:
        path.write_bytes(after)
        result.append({"path": path.relative_to(output).as_posix(),
                       "source_sha256": hashlib.sha256(before).hexdigest(),
                       "sha256": hashlib.sha256(after).hexdigest(), "bytes": len(after),
                       "categories": {"reviewed_synthetic_examples_or_generic_annotations": count}})
    return result


def project_distribution_privacy(output: Path) -> dict:
    """Remove research identities and source excerpts from a distribution copy.

    Operational detectors and their registration stay intact. A checker's synthetic
    selftest supplies its own publication-name fixture; it does not enlarge the
    actual deployment population.
    """
    output = output.resolve()
    changes = []
    prefix = "scripts/common/"
    specifications = {
        prefix + "common/axis.py": {"FLAT_EXEMPT_BY_PATH", "KINDS_BY_PATH"},
        prefix + "data-integrity/audit_filename_versioning.py": {"WHITELIST_RELATIVE"},
        prefix + "data-integrity/audit_doc_inline_dates.py": {"PATH_ALLOW"},
        prefix + "data-integrity/check_absolute_paths.py": {"EXEMPT"},
        prefix + "data-integrity/frozen_sources.py": {"SOURCE_LEDGERS", "HISTORY_ROOTS", "TRACK_RELOCATIONS"},
    }

    def publication_path(value):
        parts = PurePosixPath(value).parts if isinstance(value, str) else ()
        return bool(parts and (parts[0] == "publication" or
                    len(parts) > 1 and parts[0] in {"docs", "scripts", "logs"} and parts[1] == "publication"))

    def synthetic_track_path(value):
        if not publication_path(value):
            return value
        path = PurePosixPath(value)
        if path.name.startswith("fixture-track-"):
            return value
        return path.with_name("fixture-track-" + hashlib.sha256(path.name.encode()).hexdigest()[:8]).as_posix()

    def store(path, before, text, categories):
        after = text.encode("utf-8")
        if before == after:
            return
        path.write_bytes(after)
        changes.append({"path": path.relative_to(output).as_posix(),
                        "source_sha256": hashlib.sha256(before).hexdigest(),
                        "sha256": hashlib.sha256(after).hexdigest(), "bytes": len(after),
                        "categories": categories})

    note_rules = output / "ontology/config/tsg/RAN/formal/RAN2/capability_source_note_scopes.json"
    if note_rules.is_file():
        if not safe_source_path(output, note_rules):
            raise ValueError("unsafe_note_rule_projection_source")
        before = note_rules.read_bytes()
        value = json.loads(before)
        replaced = 0
        for record in value.get("records", []):
            if "noteSourcePlain" in record:
                text = record.pop("noteSourcePlain")
                if not isinstance(text, str) or not text:
                    raise ValueError("invalid_note_rule_plaintext")
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
                if record.get("noteSourcePlainSHA256", digest) != digest:
                    raise ValueError("conflicting_note_rule_plaintext_sha256")
                record["noteSourcePlainSHA256"] = digest
                replaced += 1
        store(note_rules, before, json.dumps(value, ensure_ascii=False, indent=2) + "\n",
              {"source_excerpt_replaced_by_sha256": replaced})

    for relative, targets in specifications.items():
        path = output / relative
        if not path.is_file():
            continue
        if not safe_source_path(output, path):
            raise ValueError("unsafe_privacy_projection_source")
        before = path.read_bytes()
        text = before.decode("utf-8")
        lines = text.splitlines(keepends=True)
        edits, removed, relocations = [], 0, 0
        for node in ast.parse(text).body:
            name = node.target.id if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) else (
                node.targets[0].id if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) else None)
            if name not in targets:
                continue
            value = ast.literal_eval(node.value)
            if name in {"FLAT_EXEMPT_BY_PATH", "KINDS_BY_PATH"}:
                replacement = dict(value)
                for key, entries in value.items():
                    is_private = publication_path(key) if name == "FLAT_EXEMPT_BY_PATH" else key.startswith("publication/paper/")
                    if is_private and entries:
                        removed += len(entries)
                        replacement[key] = ()
            elif name == "TRACK_RELOCATIONS":
                # 이동 전후의 경로 대응은 유지하고 실제 연구 이름만 합성한다.
                replacement = tuple(tuple(synthetic_track_path(path) for path in pair) for pair in value)
                relocations += sum(old != new for pair, projected in zip(value, replacement)
                                   for old, new in zip(pair, projected))
            else:
                entries = [item for item in value if not publication_path(item[0] if isinstance(item, tuple) else item)]
                removed += len(value) - len(entries)
                replacement = tuple(entries) if isinstance(value, tuple) else set(entries) if isinstance(value, set) else entries
            if replacement == value:
                continue
            updated = ast.parse(repr(replacement), mode="eval").body
            node.value = updated
            edits.append((node.lineno - 1, node.end_lineno, ast.unparse(node) + "\n"))
        for start, end, rendered in reversed(edits):
            lines[start:end] = [rendered]
        categories = {"excluded_publication_declarations": removed}
        if relocations:
            categories["synthetic_relocation_paths"] = relocations
        store(path, before, "".join(lines), categories)

    track_path = output / (prefix + "data-integrity/check_track_vocabulary_leak.py")
    if track_path.is_file():
        if not safe_source_path(output, track_path):
            raise ValueError("unsafe_privacy_projection_source")
        before = track_path.read_bytes()
        text = before.decode("utf-8")
        tree = ast.parse(text)
        fixture_ranges = [(n.lineno, n.end_lineno) for n in tree.body if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id in {"SELFTEST_RED", "SELFTEST_GREEN"} for t in n.targets)]
        doc_ranges = [(n.value.lineno, n.value.end_lineno) for n in ast.walk(tree)
                      if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)]
        dynamic_fixture_ranges = [(n.lineno, n.end_lineno) for n in tree.body
                                  if isinstance(n, ast.FunctionDef) and n.name == "_record_role_structural_selftests"]
        generic_parts = {"paper", "patent", "performance-review", "release-notes", "ongoing", "under-review"}
        path_pattern = re.compile(r"(?:(?:docs|scripts|logs)/)?publication/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]*")
        track_pattern = re.compile(r"(?i)\b(?:kdd|www)-\d{4}-[A-Za-z0-9_-]+")
        filename_pattern = re.compile(r"\b[A-Za-z_][A-Za-z0-9_-]*\.(?:md|py|json|tex)\b")

        def synthetic_filename(name):
            if name in {"README.md", "CLAUDE.md"} or name.startswith("fixture-"):
                return name
            # Keep the detector's generic marker, never a private document name.
            marker = "invention_disclosure_" if "invention_disclosure" in name else "patent_" if re.search(r"[Pp]atent", name) else ""
            if marker and name.startswith(marker + "fixture-"):
                return name
            return marker + "fixture-" + hashlib.sha256(name.encode()).hexdigest()[:8] + PurePosixPath(name).suffix

        fixture_names = set()
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.STRING and any(start <= token.start[0] <= end for start, end in fixture_ranges):
                try:
                    value = ast.literal_eval(token.string)
                except (ValueError, SyntaxError):
                    continue
                if isinstance(value, str):
                    fixture_names.update(filename_pattern.findall(value))

        def synthetic(value, fixture=False):
            def path_replacement(match):
                parts = match.group().split("/")
                index = parts.index("publication")
                return "/".join(parts[:index + 1] + [part if part in generic_parts or not part or part.startswith("fixture-") else
                    "fixture-" + hashlib.sha256(part.encode()).hexdigest()[:8] + PurePosixPath(part).suffix
                    for part in parts[index + 1:]])
            value = path_pattern.sub(path_replacement, value)
            value = track_pattern.sub("synthetic-track", value)
            return filename_pattern.sub(lambda m: synthetic_filename(m.group()) if fixture or m.group() in fixture_names else m.group(), value)

        token_edits = []
        lines = text.splitlines(keepends=True)
        offsets = [0]
        for line in lines:
            offsets.append(offsets[-1] + len(line))
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            replacement = token.string
            if token.type == tokenize.COMMENT:
                replacement = synthetic(replacement)
            elif token.type == tokenize.STRING and any(start <= token.start[0] <= end
                                                       for start, end in fixture_ranges + doc_ranges + dynamic_fixture_ranges):
                try:
                    value = ast.literal_eval(token.string)
                except (ValueError, SyntaxError):
                    continue
                if isinstance(value, str):
                    if any(start <= token.start[0] <= end for start, end in fixture_ranges + doc_ranges):
                        projected = synthetic(value, any(start <= token.start[0] <= end for start, end in fixture_ranges))
                    else:
                        # 철자 시험에 필요한 학회 표기는 유지하고 실제 트랙 이름만 합성한다.
                        projected = track_pattern.sub(lambda m: m.group().split("-", 1)[0] + "-fixture-track", value)
                    if projected != value:
                        replacement = repr(projected)
            if replacement != token.string:
                token_edits.append((offsets[token.start[0] - 1] + token.start[1], offsets[token.end[0] - 1] + token.end[1], replacement))
        for start, end, replacement in reversed(token_edits):
            text = text[:start] + replacement + text[end:]
        tree = ast.parse(text)
        selftest = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "selftest"), None)
        marker = "_distribution_observed_names"
        if selftest is not None and not any(isinstance(n, ast.Name) and n.id == marker for n in ast.walk(selftest)):
            original_body = selftest.body[1:]
            setup = ast.parse('global PUB_ONLY_MD\n_distribution_observed_names = PUB_ONLY_MD\n').body
            fixture = ast.parse('PUB_ONLY_MD = PUB_ONLY_MD | frozenset(name for _, rule, text in SELFTEST_RED if rule == "V-05" for name in BARE_MD.findall(text))').body
            restore = ast.parse('PUB_ONLY_MD = _distribution_observed_names').body
            selftest.body = [ast.Expr(value=ast.Constant(value="배포용 합성 이름 fixture로 검출기를 검사한다. 실제 publication 모집단은 변경하지 않는다.")),
                             *setup, ast.Try(body=[*fixture, *original_body], handlers=[], orelse=[], finalbody=restore)]
            ast.fix_missing_locations(selftest)
            lines = text.splitlines(keepends=True)
            lines[selftest.lineno - 1:selftest.end_lineno] = [ast.unparse(selftest) + "\n"]
            text = "".join(lines)
        store(track_path, before, text, {"synthetic_documentation_or_fixture_tokens": len(token_edits),
                                      "selftest_fixture_only": True, "operational_detectors_changed": False})

    document = output / "docs/common/standards/directory_structure_guide.md"
    if document.is_file():
        if not safe_source_path(output, document):
            raise ValueError("unsafe_privacy_projection_source")
        before = document.read_bytes()
        text = before.decode("utf-8")
        parts = re.split(r"(?m)(^## 변경 이력\s*$)", text, maxsplit=1)
        removed = 0
        if len(parts) == 3:
            paragraphs = re.split(r"(?m)(?=^- )", parts[2])
            for i in range(len(paragraphs)):
                if re.search(r"publication/(?:paper|patent)|(?:scripts|logs)/paper/|논문|특허|\bpaper/", paragraphs[i]):
                    paragraphs[i] = ""
                    removed += 1
            text = parts[0] + parts[1] + "".join(paragraphs)
        text = re.sub(r"(?i)\b(?:kdd|www)-\d{4}-[A-Za-z0-9_-]+", "배포-제외-연구트랙", text)
        store(document, before, text, {"excluded_research_history_paragraphs": removed})
    combined = {}
    for row in changes:
        previous = combined.get(row["path"])
        if previous is not None:
            row = {**row, "source_sha256": previous["source_sha256"],
                   "categories": {**previous["categories"], **row["categories"]}}
        combined[row["path"]] = row
    return {"schema": 1, "kind": "distribution_privacy_projection", "projected_files": list(combined.values()),
            "developer_sources_modified": False, "operational_predicates_modified": False,
            "scope": "excluded research identities and history; generic categories and detector registration retained"}


def empty_source_context_plan_bytes() -> bytes:
    """Initialize fresh parsers without copying a developer's source quotations."""
    raw = (json.dumps(EMPTY_TS_SOURCE_CONTEXT_PLAN, sort_keys=True) + "\n").encode("utf-8")
    stream = io.BytesIO()
    with gzip.GzipFile(fileobj=stream, mode="wb", filename="", mtime=0) as compressed:
        compressed.write(raw)
    return stream.getvalue()


def distribution_dependency_metadata(dependencies: dict) -> dict:
    """Describe private local case inputs without shipping their original paths.

    The digest identifies the UTF-8 path string, not the excluded file's bytes.
    Only generated inputs under the two product case roots are projected. The
    shipped case README/template, source paths, counters and diagnostics retain
    their existing representation.
    """
    case_roots = ("docs/capability/answer/cases", "docs/capability/feature-planning/cases")
    shared = {"docs/capability/answer/cases/README.md",
              "docs/capability/answer/cases/sr_standards_board/PROMPT_TEMPLATE_fresh_session.md"}
    projected = dict(dependencies)
    projected["edges"] = []
    for edge in dependencies.get("edges", []):
        row = dict(edge)
        target = row.get("target")
        if (row.get("kind") == "generated_input" and isinstance(target, str)
                and target not in shared
                and any(target == base or target.startswith(base + "/") for base in case_roots)):
            row.pop("target")
            row["target_kind"] = "local_private_case_input"
            row["local_input_path_sha256"] = hashlib.sha256(target.encode("utf-8")).hexdigest()
        projected["edges"].append(row)
    return projected


def refresh_distribution_dependencies(output: Path, report: dict) -> dict:
    """Recompute static diagnostics from the actual projected distribution bytes."""
    output = output.resolve()
    paths = sorted({output / row["path"] for row in [*report["files"], *report.get("generated_files", [])]
                    if (output / row["path"]).is_file()})
    plan = output / GENERATED_SOURCE_CONTEXT_PLAN
    if plan.exists() and plan.read_bytes() != empty_source_context_plan_bytes():
        raise ValueError("distribution_source_context_plan_contains_local_content")
    texts = {path: "" if path.relative_to(output).as_posix() in (*DOCUMENT_ASSETS, GENERATED_SOURCE_CONTEXT_PLAN) else
             path.read_text(encoding="utf-8", errors="replace") for path in paths}
    diagnostics, dependencies = dependency_diagnostics(output, paths, texts)
    refreshed = dict(report)
    refreshed["dependencies"] = distribution_dependency_metadata(dependencies)
    refreshed["diagnostics"] = [*diagnostics, *[row for row in report.get("diagnostics", [])
        if row["kind"].startswith("sensitive_")], *report.get("document_link_projection", {}).get("diagnostics", [])]
    return refreshed


def project_distribution_agent_skills(output: Path) -> dict:
    """Publish the selected skills in both agents' project discovery locations."""
    output = output.resolve()
    pairs, missing = [], []
    for name in AGENT_SKILLS:
        source_rel = f".claude/skills/{name}/SKILL.md"
        target_rel = f".agents/skills/{name}/SKILL.md"
        source, target = output / source_rel, output / target_rel
        if not safe_source_path(output, source):
            raise ValueError("unsafe_agent_skill_source")
        if not source.is_file():
            missing.append(source_rel)
            continue
        if not safe_source_path(output, target) or target.exists():
            raise ValueError("unsafe_or_existing_agent_skill_target")
        raw = source.read_bytes()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        shutil.copymode(source, target, follow_symlinks=False)
        pairs.append({"source": source_rel, "path": target_rel, "bytes": len(raw),
                      "sha256": hashlib.sha256(raw).hexdigest()})
    return {"pairs": pairs, "missing": missing}


def export(root: Path, output: Path, report: dict) -> dict:
    """새 후보에만 쓴다. 기존 디렉토리·파일·소스 자리 덮어쓰기를 거절한다."""
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise ValueError("output_exists")
    resolved = output.resolve()
    if resolved == root or root.is_relative_to(resolved):
        raise ValueError("output_contains_source")
    candidate_roots = (root / "logs/common/bootstrap", root / "logs/publication/internal-release")
    if resolved.is_relative_to(root) and not any(resolved.is_relative_to(base) for base in candidate_roots):
        raise ValueError("output_inside_source_tree")
    # Parent symlinks could redirect an apparently new local candidate elsewhere.
    for p in [output, *output.parents]:
        if p.is_symlink():
            raise ValueError("output_symlink_parent")
    require_cq_bindings(authored_cq_bindings(root), report["files"])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir(exist_ok=False)
    for row in report["files"]:
        rel = PurePosixPath(row["path"])
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError("unsafe_manifest_path")
        src, dst = root / rel.as_posix(), output / rel.as_posix()
        if not safe_source_path(root, src) or not src.is_file():
            raise ValueError("source_changed_type")
        data = src.read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError("source_changed_during_export")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        shutil.copymode(src, dst, follow_symlinks=False)
    generated = []
    for rel, text in generated_files(report).items():
        p = output / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        generated.append({"path": rel, "bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    # Generated files replace the corresponding selected bytes, including root
    # entrypoints in a checkout that already contains the distribution.
    generated_paths = {row["path"] for row in generated}
    report = dict(report)
    report["files"] = [row for row in report["files"] if row["path"] not in generated_paths]
    feature_projection = prepare_feature_flywheel(root, output, report["files"])
    if feature_projection is not None:
        projected = set(feature_projection["projected_files"])
        projection_manifest = "docs/capability/feature-planning/flywheel/distribution.json"
        projected.add(projection_manifest)
        report["files"] = [row for row in report["files"] if row["path"] not in projected]
        for rel in sorted(projected):
            raw = (output / rel).read_bytes()
            generated.append({"path": rel, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
        report["feature_flywheel_projection"] = feature_projection
    privacy_projection = project_distribution_privacy(output)
    private_projected = {row["path"] for row in privacy_projection["projected_files"]}
    report["files"] = [row for row in report["files"] if row["path"] not in private_projected]
    generated = [row for row in generated if row["path"] not in private_projected]
    generated.extend({key: row[key] for key in ("path", "bytes", "sha256")}
                     for row in privacy_projection["projected_files"])
    report["privacy_projection"] = privacy_projection
    operational_projection = project_distribution_operational_references(output)
    operational_paths = {row["path"] for row in operational_projection["projected_files"]}
    report["files"] = [row for row in report["files"] if row["path"] not in operational_paths]
    generated = [row for row in generated if row["path"] not in operational_paths]
    generated.extend({key: row[key] for key in ("path", "bytes", "sha256")}
                     for row in operational_projection["projected_files"])
    report["operational_reference_projection"] = operational_projection
    document_projection = project_distribution_document_links(output)
    projected_documents = {row["path"] for row in document_projection["projected_files"]}
    report["files"] = [row for row in report["files"] if row["path"] not in projected_documents]
    generated = [row for row in generated if row["path"] not in projected_documents]
    generated.extend({key: row[key] for key in ("path", "bytes", "sha256")}
                     for row in document_projection["projected_files"])
    report["document_link_projection"] = document_projection
    report["diagnostics"] = [*report["diagnostics"], *document_projection["diagnostics"]]
    # 검토 규칙의 입력 해시는 앞선 개인정보·운영 참조·문서 링크 변환 뒤의 파일에 대응한다.
    # 이 순서를 유지해야 같은 배포본을 다시 선별할 때도 검토된 출력으로 판정할 수 있다.
    reviewed_projection = project_reviewed_distribution_content(output)
    reviewed_paths = {row["path"] for row in reviewed_projection}
    report["files"] = [row for row in report["files"] if row["path"] not in reviewed_paths]
    generated = [row for row in generated if row["path"] not in reviewed_paths]
    generated.extend({key: row[key] for key in ("path", "bytes", "sha256")}
                     for row in reviewed_projection)
    report["reviewed_content_projection"] = {"policy": REVIEWED_CONTENT_POLICY,
                                           "projected_files": reviewed_projection}
    skill_projection = project_distribution_agent_skills(output)
    report["agent_skill_projection"] = skill_projection
    generated.extend({key: row[key] for key in ("path", "bytes", "sha256")}
                     for row in skill_projection["pairs"])
    git = subprocess.run(["git", "-c", "init.templateDir=", "init", "--quiet", str(output)], capture_output=True, timeout=30)
    if git.returncode:
        raise ValueError("git_init_failed")
    # Only the declaration module is imported; import no credentials, model or DB clients.
    code = "import pathlib,sys; r=pathlib.Path.cwd(); sys.path.insert(0,str(r/'scripts/common/common')); import axis; assert axis.PROJECT_ROOT == r; print('ROOT_IMPORT_PASS')"
    axis_file = output / "scripts/common/common/axis.py"
    smoke = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=output, capture_output=True, timeout=30) if axis_file.is_file() else None
    validation = {"git_history_copied": False, "git_initialized": True, "axis_root_import": "pass" if smoke and smoke.returncode == 0 else "fail", "network_calls": 0, "database_calls": 0, "commits": 0, "uploads": 0}
    report = dict(report)
    report["state"] = "local_source_candidate"
    report["generated_files"] = generated
    report = refresh_distribution_dependencies(output, report)
    payload = {row["path"] for key in ("files", "generated_files") for row in report[key]}
    if any(path.startswith(ENGLISH_DOCS) for path in payload):
        missing, orphaned = bilingual_document_coverage(payload)
        report["diagnostics"].extend(
            {"path": path, "line": 0, "kind": kind, "severity": "error"}
            for kind, paths in (("missing_english_document", missing),
                                ("english_document_without_source", orphaned))
            for path in sorted(paths))
    report["diagnostics"].extend({"path": rel, "line": 0,
                                  "kind": "missing_agent_skill", "severity": "error"}
                                 for rel in skill_projection["missing"])
    report["export_validation"] = validation
    if validation["axis_root_import"] != "pass":
        report["diagnostics"] = [*report["diagnostics"], {"path": "scripts/common/common/axis.py", "line": 0, "kind": "export_root_import_failed", "severity": "error"}]
    (output / "internal_release_manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    (output / "internal_release_diagnostics.json").write_text(json.dumps({"summary": summary(report), "diagnostics": report["diagnostics"]}, ensure_ascii=False, indent=2) + "\n")
    return report


def prepare_feature_flywheel(root: Path, output: Path, records: list[dict]) -> dict | None:
    """선별 소스의 별도 스냅샷에서 기존 교훈과 새 PC의 빈 사이클 기록을 준비한다."""
    prefix = "docs/capability/feature-planning/flywheel/lessons/"
    required = {prefix + name for name in (
        "taxonomy.yaml", "patterns.yaml", "fix_recipes.yaml", "antipatterns.yaml", "rule_registry.yaml", "stats.yaml")}
    paths = {row["path"] for row in records}
    if not required.intersection(paths):
        return None
    helper = "scripts/capability/feature-planning/prepare_flywheel_distribution.py"
    if not required.issubset(paths) or helper not in paths:
        raise ValueError("incomplete_feature_flywheel_distribution_inputs")
    with tempfile.TemporaryDirectory(prefix="spectra-feature-donor-") as temporary:
        donor = Path(temporary).resolve() / "source"
        for existing in (root.resolve(), output.resolve()):
            if donor.is_relative_to(existing) or existing.is_relative_to(donor):
                raise ValueError("feature_donor_must_be_disjoint")
        # Copy only the already selected candidate, preserving links for rejection.
        # The source repository can contain excluded data and is never copied here.
        if (output / ".git").is_symlink():
            raise ValueError("feature_donor_symlink")
        shutil.copytree(output, donor, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        if any(path.is_symlink() for path in donor.rglob("*")):
            raise ValueError("feature_donor_symlink")
        for row in records:
            relative = PurePosixPath(row["path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("unsafe_manifest_path")
            path = donor / relative.as_posix()
            if not safe_source_path(donor, path) or not path.is_file():
                raise ValueError("feature_donor_changed_type")
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError("feature_donor_changed_bytes")
        # The original gate locates its root through .git; no Git history is copied.
        (donor / ".git").mkdir(exist_ok=False)
        code = (
            "import importlib.util,json,pathlib,sys\n"
            "source,target,original=map(pathlib.Path,sys.argv[1:4])\n"
            f"spec=importlib.util.spec_from_file_location('_internal_flywheel_distribution',source/{helper!r})\n"
            "module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)\n"
            "records=json.load(sys.stdin)\n"
            "prepared=(original/module.MANIFEST).exists()\n"
            "proof=(module.preserve_prepared_distribution(original,target,source_records=records) if prepared "
            "else module.prepare_distribution(source,target,source_records=records))\n"
            "print(json.dumps(proof))\n"
        )
        # Isolate the helper's path/module cache from the temporary donor lifetime.
        result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(donor), str(output.resolve()), str(root.resolve())],
                                input=json.dumps(records), capture_output=True, text=True, timeout=60)
        if result.returncode:
            detail = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "no error detail"
            raise ValueError("feature_flywheel_distribution_failed: " + detail)
        return json.loads(result.stdout)


def package(candidate: Path, archive: Path) -> dict:
    """검증한 후보와 유효한 빈 Git 디렉터리를 재현 가능한 tar.gz로 묶는다."""
    candidate, archive = candidate.resolve(), archive.absolute()
    if archive.exists() or archive.is_symlink():
        raise ValueError("archive_exists")
    if archive.resolve().is_relative_to(candidate):
        raise ValueError("archive_inside_candidate")
    if any(p.is_symlink() for p in archive.parents):
        raise ValueError("archive_symlink_parent")
    manifest = candidate / "internal_release_manifest.json"
    if not safe_source_path(candidate, manifest):
        raise ValueError("unsafe_candidate_manifest")
    manifest_bytes = manifest.read_bytes()
    report = json.loads(manifest_bytes)
    if report.get("state") != "local_source_candidate" or any(
            row.get("severity") == "error" for row in report.get("diagnostics", [])):
        raise ValueError("candidate_has_errors")
    plan = candidate / GENERATED_SOURCE_CONTEXT_PLAN
    if not safe_source_path(candidate, plan) or not plan.is_file() or plan.read_bytes() != empty_source_context_plan_bytes():
        raise ValueError("distribution_source_context_plan_missing_or_filled")
    expected = {}
    for row in [*report["files"], *report["generated_files"]]:
        name = PurePosixPath(row["path"])
        if name.is_absolute() or ".." in name.parts or name.as_posix() in expected:
            raise ValueError("unsafe_or_duplicate_manifest_path")
        expected[name.as_posix()] = row
    require_cq_bindings(authored_cq_bindings(candidate), list(expected.values()))
    metadata = {"internal_release_manifest.json", "internal_release_diagnostics.json"}
    git_files = {".git/HEAD", ".git/config"}
    paths = sorted(candidate.rglob("*"))
    if any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in paths):
        raise ValueError("candidate_symlink_or_special_file")
    actual = {p.relative_to(candidate).as_posix() for p in paths if p.is_file()}
    if actual != set(expected) | metadata | git_files:
        raise ValueError("candidate_file_set_mismatch")
    # objects/refs are empty but required: without them Git can discover a parent
    # repository instead. Include directory entries explicitly in the archive.
    for name in (".git/objects", ".git/refs"):
        if not (candidate / name).is_dir():
            raise ValueError("candidate_git_directories_missing")
    config = configparser.ConfigParser()
    config.read_string((candidate / ".git/config").read_text(encoding="utf-8"))
    if config.sections() != ["core"] or dict(config["core"]) not in (
            {"repositoryformatversion": "0", "filemode": mode, "bare": "false", "logallrefupdates": "true"}
            for mode in ("true", "false")):
        raise ValueError("candidate_git_config_not_empty")
    head = (candidate / ".git/HEAD").read_text()
    if not re.fullmatch(r"ref: refs/heads/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\n", head) or ".." in head:
        raise ValueError("candidate_git_head_not_empty")
    git = subprocess.run(["git", "--git-dir", str(candidate / ".git"), "--work-tree", str(candidate),
                          "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=30)
    if git.returncode or Path(git.stdout.strip()).resolve() != candidate:
        raise ValueError("candidate_git_root_mismatch")
    payload = {}
    for p in paths:
        if not p.is_file():
            continue
        rel, data = p.relative_to(candidate).as_posix(), p.read_bytes()
        if rel in expected and (len(data) != expected[rel]["bytes"] or
                hashlib.sha256(data).hexdigest() != expected[rel]["sha256"]):
            raise ValueError("candidate_hash_or_size_mismatch")
        payload[rel] = data
    if payload["internal_release_manifest.json"] != manifest_bytes:
        raise ValueError("candidate_manifest_changed")
    archive.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with archive.open("xb") as stream:
            created = True
            with gzip.GzipFile(fileobj=stream, mode="wb", filename="", mtime=0) as compressed:
                with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as bundle:
                    for p in [candidate, *paths]:
                        rel = p.relative_to(candidate).as_posix()
                        info = tarfile.TarInfo("spectra" if rel == "." else "spectra/" + rel)
                        info.uid = info.gid = info.mtime = 0
                        info.uname = info.gname = ""
                        info.mode = p.stat().st_mode & 0o777
                        if p.is_dir():
                            info.type = tarfile.DIRTYPE
                            bundle.addfile(info)
                        else:
                            data = payload[rel]
                            info.size = len(data)
                            bundle.addfile(info, io.BytesIO(data))
        after = {p.relative_to(candidate).as_posix() for p in candidate.rglob("*") if p.is_file()}
        if after != actual or any(not safe_source_path(candidate, candidate / rel) or
                                  (candidate / rel).read_bytes() != data for rel, data in payload.items()):
            raise ValueError("candidate_changed_during_packaging")
    except BaseException:
        if created:
            archive.unlink(missing_ok=True)
        raise
    return {"state": "local_candidate_packaged", "archive": str(archive),
            "bytes": archive.stat().st_size, "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "files": len(payload), "directories": sum(p.is_dir() for p in [candidate, *paths]),
            "git_history_files": 0, "empty_git_directories_preserved": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="검사할 소스 저장소. 기본은 이 스크립트가 속한 저장소")
    parser.add_argument("--output", type=Path, help="명시한 새 폴더에만 후보 생성. 기본은 쓰기 없는 계획")
    parser.add_argument("--archive", type=Path, help="새 tar.gz 생성. --output과 함께 내보내거나 --source의 기존 후보를 포장")
    parser.add_argument("--details", action="store_true", help="파일 목록과 값이 제거된 의존 진단도 stdout에 표시")
    args = parser.parse_args(argv)
    try:
        root = args.source.resolve() if args.source else next((p for p in Path(__file__).resolve().parents if (p / ".git").exists()), None)
        if root is None:
            raise ValueError("source_root_marker_missing")
        if not root.is_dir():
            raise ValueError("source_missing")
        if args.archive and not args.output:
            print(json.dumps(package(root, args.archive), ensure_ascii=False, indent=2))
            return 0
        report = inventory(root)
        if args.output:
            report = export(root, args.output, report)
            if args.archive:
                report["archive"] = package(args.output, args.archive)
    except (ValueError, OSError, configparser.Error, subprocess.TimeoutExpired) as e:
        print(json.dumps({"state": "preparation_failed", "reason": str(e) if isinstance(e, ValueError) else type(e).__name__}))
        return 2
    result = report if args.details else summary(report)
    if "archive" in report:
        result["archive"] = report["archive"]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if any(d["severity"] == "error" for d in report["diagnostics"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
