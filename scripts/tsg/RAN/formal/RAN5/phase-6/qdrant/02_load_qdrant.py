#!/usr/bin/env python3
"""
Phase-6 Qdrant 적재 스크립트
Spec: docs/tsg/RAN/formal/RAN5/phase-6/design-spec/tdoc_vectordb_specs(Tdoc).md §3.4

기능:
- chunks.json 파일 로드
- embedding_registry에 컬렉션명으로 등록된 로컬 인코더로 임베딩 생성
- Qdrant에 벡터 적재

사용법:
    python 02_load_qdrant.py [--wg RAN5] [--collection ran5_tdoc_chunks] [--recreate]
"""

import json
import argparse
import functools
from pathlib import Path
from typing import Generator
from dataclasses import dataclass
import time

from dotenv import load_dotenv

# .env 파일 로드
load_dotenv(Path(__file__).resolve().parents[7] / ".env")
from qdrant_client import QdrantClient
from qdrant_client.http import models
from qdrant_client.http.models import Distance, VectorParams, PointStruct
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[7]
# 임베딩 입력 한도는 토큰 단위다. 모든 WG가 scripts/common/common의 공통 청커를 사용한다.
_SCRIPTS_COMMON = PROJECT_ROOT / "scripts" / "common"
if str(_SCRIPTS_COMMON) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_COMMON))
# 컬렉션별 인코더 모델명·차원은 embedding_registry에서 조회한다.
from common import qdrant_generation  # noqa: E402
from common.embedding_progress import format_tdoc_progress  # noqa: E402
from common.embedding_registry import (  # noqa: E402
    TRUNCATED,
    embed_local,
    encoder_for,
    local_encoder_for,
)
from common.gpu_duty import rested  # noqa: E402
# 여러 회의에서 같은 TDoc 번호를 사용한 경우 DECLARED_OWNER에 지정된 회의의 청크만 적재한다.
# 게이트 52도 같은 공통 선언을 사용한다(§0.5).
from common.tdoc_ownership import drop_misplaced  # noqa: E402
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse


# Qdrant 호출 제한 시간은 120초다. 기존 httpx 기본값 5초를 넘긴 업서트로
# 5시간 적재가 중단된 기록을 반영한다. phase-7 적재기와 같은 값을 사용한다.
QDRANT_TIMEOUT = 120


def _with_retry(fn, *a, **kw):
    """이 적재기의 대기 한도와 시간 함수를 공통 재시도에 전달한다."""
    from common.qdrant_retry import call_with_retry
    return call_with_retry(fn, a, kw, max_wait=QDRANT_TIMEOUT, sleep=time.sleep)


# =============================================================================
# 설정
# =============================================================================

DEFAULT_WG = "RAN5"

def get_parsed_base(wg: str) -> Path:
    return PROJECT_ROOT / "vectordb" / "parsed" / "tdocs" / wg


@dataclass
class Config:
    """설정.

    임베딩 모델과 차원은 scripts/common/common/embedding_registry.py의 컬렉션별
    설정으로 조회한다. Qdrant는 벡터 차원으로 입력을 검사하므로, 적재기와 질의기가
    서로 다른 모델을 사용해도 차원이 같으면 이 검사로 구분할 수 없다.
    """
    # Qdrant
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    collection_name: str = "ran5_tdoc_chunks"

    # batch_size는 임베딩·업서트 호출에 모을 청크 수이고,
    # encode_batch_size는 로컬 모델의 한 번의 forward에 넣을 문장 수다.
    # 청크 길이와 장비 메모리에 맞춰 두 값을 따로 조절한다.
    batch_size: int = 0  # 0 = provider 기본값
    encode_batch_size: int = 0  # 0 = provider 기본값 (local 전용)

    # 경로
    parsed_base: Path = None  # Set based on WG

    def __post_init__(self):
        self.encoder = encoder_for(self.collection_name)
        local = self.encoder.provider == "local"
        if not self.batch_size:
            self.batch_size = 128 if local else 30
        if not self.encode_batch_size:
            self.encode_batch_size = 4 if local else self.batch_size

    @property
    def embedding_model(self) -> str:
        return self.encoder.model

    @property
    def embedding_dim(self) -> int:
        return self.encoder.dim


# =============================================================================
# 임베딩 클라이언트
# =============================================================================

class EmbeddingClient:
    """컬렉션명에 등록된 인코더로 임베딩한다.

    인코더는 scripts/common/common/embedding_registry.py의 컬렉션별 설정으로 조회한다.
    로컬 인코더만 허용하므로
    선언이 원격 인코더이면 local_encoder_for에서 오류를 낸다.
    """

    def __init__(self, config: Config):
        self.config = config
        # local_encoder_for로 적재 시작 전에 로컬 인코더 선언을 확인한다.
        local_encoder_for(config.collection_name)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """로컬 인코더로 텍스트를 임베딩한다.

        입력 한도에 따른 절단과 절단 건수 집계는 embed_local이 인코더 토크나이저로 처리한다.
        tiktoken으로 사전 절단하면 인코더의 입력 한도와 다를 수 있고,
        사전에 제거한 텍스트는 embed_local의 절단 집계에도 포함되지 않는다.

        빈 입력은 빈 목록을 반환한다. 로컬 호출의 예외는 재시도나 대체 벡터 없이
        호출자에게 전달한다.
        """
        if not texts:
            return []
        return rested(embed_local, self.config.encoder, texts,
                      batch_size=self.config.encode_batch_size)


# 이번 적재 호출이 만든 임시 컬렉션의 정리 대상.
_STAGING_OPEN: list = []


def _abandon_staging_on_error(load):
    """적재 예외 시 임시 컬렉션 정리 후 원래 예외를 전달한다.

    정상 경로의 abandon_replace 는 적재 루프가 끝까지 돈 뒤에만 불리므로, 루프 도중의 예외는
    일부 입력만 적재된 임시 컬렉션을 남길 수 있다. 정리 시 원 컬렉션은 추가로 수정하지 않는다.
    주의: 옮기기(promote)가 시작된 뒤에는 abandon_replace 가 임시 컬렉션을 지우지 않는다 — 원
    컬렉션이 이미 지워졌을 수 있어 임시 컬렉션이 새 입력을 저장한 유일한 컬렉션이다.
    주의: 프로세스가 강제 종료(SIGKILL · OOM)되면 이 정리도 돌지 않는다. 남은 임시 컬렉션은 다음
    --recreate 가 다시 임시 컬렉션을 고를 때 prepare_staging 이 지운다.
    """
    @functools.wraps(load)
    def run(*args, **kwargs):
        start = len(_STAGING_OPEN)
        try:
            return load(*args, **kwargs)
        except BaseException:
            for manager in _STAGING_OPEN[start:]:
                try:
                    manager.abandon_replace()
                except BaseException as e:
                    try:
                        print(f"  ⚠️ 임시 컬렉션 {manager.name} 삭제 실패({e}) — 원래 예외를 다시 전달합니다", flush=True)
                    except BaseException:
                        pass
            raise
        finally:
            del _STAGING_OPEN[start:]
    return run


# =============================================================================
# Qdrant 관리
# =============================================================================

class QdrantManager:
    """Qdrant 컬렉션 관리"""

    def __init__(self, config: Config):
        self.config = config
        self.client = QdrantClient(
            host=config.qdrant_host,
            port=config.qdrant_port,
        timeout=QDRANT_TIMEOUT,
        )
        # 실제 쓰기 대상 컬렉션명. staging 방식이면 교체 완료 전까지 임시 이름을 사용한다.
        self.name = config.collection_name
        self.mode = None                  # qdrant_generation.ABSENT / IN_PLACE / STAGING
        self.replace_chunk_type = "all"   # 교체 범위("header"/"body" 면 그 chunkType 점만)
        self.upserted: set = set()        # 이번 실행에서 적재한 ID; 교체 후 삭제 대상에서 제외한다.
        self.promoting = False            # finish_replace 가 옮기기를 시작했는가 — 시작 뒤에는 임시 컬렉션을 삭제하지 않는다

    def close(self):
        """이 적재 호출이 연 클라이언트를 정리한다."""
        self.client.close()

    def create_collection(self, recreate: bool = False, chunk_type: str = "all"):
        """적재할 컬렉션을 생성하거나 기존 컬렉션을 선택한다.

        recreate=False 면 있는 컬렉션을 그대로 쓰고 없으면 만든다.
        recreate=True 여도 여기서 기존 점을 지우지 않는다. 벡터 설정(차원 · 거리)이 같으면
        같은 컬렉션에 새 세대를 덮어쓰고, 적재가 끝난 뒤 finish_replace 가 이번 실행이 올린
        id에 없는 포인트를 삭제한다. chunk_type 이 "header"/"body" 면 그 chunkType 포인트만 삭제 대상으로
        본다. 설정이 다르면 임시 컬렉션에 적재하고 finish_replace 가 원 이름으로 옮긴다
        (chunkType 부분 교체는 설정이 다르면 다른 chunkType 점을 옮길 수 없어 거부한다).
        in_place 적재 중 같은 ID의 포인트는 즉시 덮어쓴다. 이번 입력에 없는 기존 ID는
        적재 완료 후에만 삭제한다(scripts/common/common/qdrant_generation.py).
        """
        collection_name = self.config.collection_name
        exists = any(c.name == collection_name for c in self.client.get_collections().collections)
        if not exists:
            self._create(collection_name)
            if recreate:
                self.mode = qdrant_generation.ABSENT
                self.replace_chunk_type = chunk_type
            return
        if not recreate:
            print(f"  기존 컬렉션 사용: {collection_name}")
            return
        self.mode = qdrant_generation.plan_replace(
            self.client, collection_name, self.config.embedding_dim, Distance.COSINE)
        self.replace_chunk_type = chunk_type
        if self.mode == qdrant_generation.IN_PLACE:
            self._index(collection_name)
            print(f"  새 입력을 덮어쓴 뒤 이번 실행의 ID에 없는 기존 포인트를 삭제합니다: {collection_name} (chunkType={chunk_type})")
            return
        if chunk_type in ("header", "body"):
            raise RuntimeError(
                f"{collection_name}: 벡터 설정이 달라 chunkType={chunk_type} 부분 교체를 할 수 없다"
                " — 기존 컬렉션을 바꾸지 않는다(--chunk-type all 로 전체를 교체한다)")
        # 주의: prepare_staging 이 임시 컬렉션 생성·색인 실패 시에도 삭제를 시도하도록, 부르기 전에
        # 임시 컬렉션 이름을 저장하고 생성·색인 실패 시 정리할 대상으로 등록한다.
        self.name = qdrant_generation.staging_name(collection_name)
        _STAGING_OPEN.append(self)
        self.name = qdrant_generation.prepare_staging(
            self.client, collection_name, self._create, call=_with_retry)
        print(f"  벡터 설정이 달라 임시 컬렉션에 적재한 뒤 원 이름으로 옮긴다: {self.name}")

    def finish_replace(self) -> int:
        """--recreate 의 마지막 단계. 새 입력을 모두 적재한 뒤에만 부른다.

        in_place 면 이번 실행이 올린 id 밖의 점을 지우고, staging 이면 임시 컬렉션을 원
        이름으로 옮긴다. 지우거나 옮긴 점 수를 돌려준다.
        """
        collection_name = self.config.collection_name
        if self.mode == qdrant_generation.IN_PLACE:
            scope = None
            if self.replace_chunk_type in ("header", "body"):
                scope = models.Filter(must=[models.FieldCondition(
                    key="chunkType", match=models.MatchValue(value=self.replace_chunk_type))])
            return qdrant_generation.prune_outside(
                self.client, collection_name, self.upserted, scroll_filter=scope, call=_with_retry)
        if self.mode == qdrant_generation.STAGING:
            self.promoting = True
            moved = qdrant_generation.promote_staging(
                self.client, self.name, collection_name, self._create,
                expected=len(self.upserted), call=_with_retry)
            self.name = collection_name
            return moved
        return 0

    def abandon_replace(self) -> None:
        """교체 시작 전의 임시 컬렉션을 삭제한다. in_place에 이미 반영된 포인트는 복구하지 않는다."""
        collection_name = self.config.collection_name
        # 주의: promote_staging 은 원 컬렉션을 먼저 지우고 옮기므로, 옮기기가 시작된 뒤의 임시
        # 컬렉션은 새 입력을 저장한 유일한 컬렉션일 수 있다. 그때는 삭제하지 않고 보존한다.
        if self.mode == qdrant_generation.STAGING and self.name != collection_name and not self.promoting:
            _with_retry(self.client.delete_collection, self.name)
            self.name = collection_name

    def _create(self, collection_name: str):
        print(f"  컬렉션 생성: {collection_name}")
        self.client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(
                size=self.config.embedding_dim,
                distance=Distance.COSINE
            )
        )
        self._index(collection_name)

    def _index(self, collection_name: str):
        """페이로드 인덱스를 만든다. 이미 있는 인덱스에 다시 불러도 된다."""
        # 인덱스 생성 (메타데이터 필터링용)
        print("  인덱스 생성 중...")

        # 텍스트 필드 인덱스
        for field in ["tdocNumber", "meetingId", "type", "sectionTitle", "release", "agendaItem", "chunkId"]:
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name=field,
                field_schema=models.PayloadSchemaType.KEYWORD
            )

        # 배열 필드 인덱스 (source는 여러 회사 가능)
        self.client.create_payload_index(
            collection_name=collection_name,
            field_name="source",
            field_schema=models.PayloadSchemaType.KEYWORD
        )

        print("  ✅ 컬렉션 및 인덱스 생성 완료")

    def upsert_points(self, points: list[PointStruct]):
        """포인트 적재"""
        if not points:
            return

        _with_retry(self.client.upsert,
            collection_name=self.name,
            points=points
        )
        self.upserted.update(p.id for p in points)

    def get_collection_info(self) -> dict:
        """컬렉션 정보 조회"""
        info = self.client.get_collection(self.name)
        return {
            "vector_size": info.config.params.vectors.size,
            "points_count": info.points_count
        }

    def existing_point_ids(self, ids: list[int], batch: int = 1000) -> set[int]:
        """주어진 point id 중 컬렉션에 이미 있는 것만 돌려준다.

        재개 시 이미 존재하는 포인트 ID를 확인한다. point id는 (tdocNumber, chunkIndex)로
        계산하므로 입력을 나열한 순서와 무관하다.
        """
        found: set[int] = set()
        for i in range(0, len(ids), batch):
            got = self.client.retrieve(
                collection_name=self.name,
                ids=ids[i:i + batch],
                with_payload=False,
                with_vectors=False,
            )
            found.update(int(p.id) for p in got)
        return found


# =============================================================================
# 데이터 로더
# =============================================================================

def load_chunks_from_directory(
    base_path: Path, meetings: list[str] | None = None,
    no_output: list[str] | None = None,
    accepted_output_tdocs: set[str] | None = None,
    tdoc_numbers: set[str] | None = None,
) -> Generator[dict, None, None]:
    """
    파싱된 chunks.json 파일들을 순회하며 청크 반환

    구조: base_path/{meeting_id}/{tdoc_number}/chunks.json

    Args:
        base_path: vectordb/parsed/tdocs/{WG}/ 경로
        meetings: 대상 미팅 ID 리스트 (None이면 전체).
                  예: ["RAN1#124b"] → 해당 미팅 디렉토리만 순회.
    """
    meeting_filter = set(meetings) if meetings else None

    for meeting_dir in sorted(base_path.iterdir()):
        if not meeting_dir.is_dir():
            continue

        meeting_id = meeting_dir.name

        if meeting_filter and meeting_id not in meeting_filter:
            continue

        for tdoc_dir in sorted(meeting_dir.iterdir()):
            if not tdoc_dir.is_dir():
                continue
            # 파싱 폴더의 TDoc 번호로 먼저 선택해 비대상 JSON은 열지 않는다.
            if tdoc_numbers is not None and tdoc_dir.name not in tdoc_numbers:
                continue

            chunks_file = tdoc_dir / "chunks.json"
            if not chunks_file.exists():
                # 문서 디렉토리에 chunks.json이 없음을 no_output에 기록한다.
                if no_output is not None:
                    no_output.append(f"{meeting_id}/{tdoc_dir.name}")
                continue

            with open(chunks_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            if not isinstance(data, dict) or not isinstance(data.get("chunks"), list):
                raise ValueError("chunks는 객체의 목록이어야 합니다")
            if not isinstance(data.get("metadata", {}), dict):
                raise ValueError("metadata는 객체여야 합니다")
            if any(not isinstance(chunk, dict) for chunk in data["chunks"]):
                raise ValueError("청크는 객체여야 합니다")

            tdoc_number = data.get("tdocNumber", tdoc_dir.name)
            if accepted_output_tdocs is not None and isinstance(tdoc_number, str):
                accepted_output_tdocs.add(tdoc_number)
            metadata_base = data.get("metadata", {})
            # payload의 type은 KG의 Tdoc.type(3GPP 문서 목록의 유형)이다. 파서의 type은 본문을 어떤 규칙으로
            # 자를지 고른 값이라('LS_in' · 'report' · 양식 없는 pCR 은 'discussion') 유형 필터에 쓸 수 없다 —
            # KG 에 문서가 없어 metadata 에 type 이 비었을 때만 대신 쓴다.
            doc_type = metadata_base.get("type") or data.get("type", data.get("docType", ""))

            for chunk in data.get("chunks", []):
                chunk_index = chunk.get("chunkIndex", 0)
                yield {
                    **({"chunkType": chunk["chunkType"]} if "chunkType" in chunk else {}),
                    "chunkId": chunk.get("chunkId", f"{tdoc_number}-{chunk_index:03d}"),
                    "tdocNumber": tdoc_number,
                    "meetingId": meeting_id,
                    "type": doc_type,
                    "chunkIndex": chunk_index,
                    "sectionTitle": chunk.get("sectionTitle", ""),
                    "content": chunk.get("content", ""),
                    "tokenCount": chunk.get("tokenCount", 0),
                    # 메타데이터 (Neo4j에서 가져온 것)
                    "source": metadata_base.get("source", []),
                    "release": metadata_base.get("release", ""),
                    "agendaItem": metadata_base.get("agendaItem", ""),
                    "title": metadata_base.get("title", ""),
                    **{key: metadata_base[key] for key in ("registeredTitle", "coverSourceTitle",
                        "sourceMetadataStatus", "bodySourceMetadata") if key in metadata_base}
                }


def report_id_collisions(chunks: list[dict]) -> list[str]:
    """같은 포인트 ID에 서로 다른 본문이 지정된 청크의 회의 ID를 보고한다.

    ID는 (tdocNumber, chunkIndex)로 계산한다. 같은 ID의 upsert는 이전 값을 덮어쓰므로
    서로 다른 본문이 있으면 입력 순서에 따라 최종 값이 달라진다.
    본문이 같은 중복은 보고하지 않으며, 지정 회의 선택은 공통 DECLARED_OWNER를 사용한다.
    이 함수는 입력을 변경하지 않고 충돌 목록을 반환한다.
    """
    import hashlib

    seen: dict[int, tuple[str, str]] = {}
    out: list[str] = []
    for c in chunks:
        pid = generate_point_id(c["tdocNumber"], c["chunkIndex"])
        sha = hashlib.md5((c.get("content") or "").encode("utf-8")).hexdigest()
        prev = seen.get(pid)
        if prev is not None and prev[1] != sha:
            out.append(f"{c['tdocNumber']}#{c['chunkIndex']}: "
                       f"{prev[0]} ↔ {c['meetingId']} → 마지막 upsert({c['meetingId']})가 같은 ID를 덮어씁니다")
        seen[pid] = (c["meetingId"], sha)
    return out


def generate_point_id(tdoc_number: str, chunk_index: int) -> int:
    """포인트 ID 생성: tdocNumber_chunkIndex"""
    # Qdrant UUID 형식으로 변환하거나 정수 사용
    # 여기서는 해시 기반 정수 ID 사용
    import hashlib
    id_str = f"{tdoc_number}_{chunk_index}"
    hash_obj = hashlib.md5(id_str.encode())
    # 64비트 정수로 변환 (Qdrant는 unsigned 64-bit integer 지원)
    return int(hash_obj.hexdigest()[:16], 16)


# =============================================================================
# 메인 로직
# =============================================================================

def _close_qdrant_client(manager) -> None:
    """원래 처리 예외를 보존하며 이번 호출의 Qdrant 클라이언트를 닫는다."""
    active_error = sys.exc_info()[0] is not None
    try:
        manager.client.close()
    except BaseException as error:
        if not active_error:
            raise
        try:
            print(f"  ⚠️ Qdrant 종료 실패({error}) — 원래 처리 예외를 유지합니다", flush=True)
        except BaseException:
            pass


def load_to_qdrant(config: Config, recreate: bool = False, resume: bool = False,
                   meetings: list[str] | None = None, chunk_type: str = "all"):
    """Qdrant 적재 메인 함수.

    meetings: 대상 미팅 ID 리스트 (None이면 전체). 파싱 산출 디렉토리 이름과
              같은 canonical 형태여야 한다.
    chunk_type: "all"/"header"/"body". header/body 지정 시 해당 chunkType만 적재.
    """

    print("=" * 70)
    print("Phase-6 Qdrant 적재")
    print("=" * 70)
    print(f"컬렉션: {config.collection_name}")
    print(f"임베딩 모델: {config.embedding_model}")
    print(f"입력 경로: {config.parsed_base}")
    print(f"Resume 모드: {resume}")
    print(f"Chunk Type: {chunk_type}")
    print("=" * 70)

    # 1. 클라이언트 초기화
    print("\n[1] 클라이언트 초기화")

    try:
        embedding_client = EmbeddingClient(config)
        # 실제로 조회한 인코더의 provider·모델·차원을 출력한다.
        print(
            f"  ✅ 임베딩 클라이언트 초기화 — {config.encoder.provider} "
            f"/ {config.encoder.model} / {config.encoder.dim}차원"
        )
    except ValueError as e:
        print(f"  ❌ {e}")
        return 1

    try:
        qdrant_manager = QdrantManager(config)
        print("  ✅ Qdrant 클라이언트 초기화")
    except Exception as e:
        print(f"  ❌ Qdrant 연결 실패: {e}")
        return 1

    try:
        return _load_with_clients(config, embedding_client, qdrant_manager,
                                  recreate, resume, meetings, chunk_type)
    finally:
        _close_qdrant_client(qdrant_manager)


@_abandon_staging_on_error
def _load_with_clients(config: Config, embedding_client: EmbeddingClient,
                       qdrant_manager: QdrantManager, recreate: bool, resume: bool,
                       meetings: list[str] | None, chunk_type: str) -> int:
    """이번 호출의 클라이언트로 적재하며 예외 시 staging을 먼저 정리한다."""
    # 2. 컬렉션 생성/확인
    print("\n[2] 컬렉션 설정")

    # 재개 시 (tdocNumber, chunkIndex)로 계산한 포인트 ID의 존재 여부를 확인한다.
    # 기존 포인트 수만큼 입력 앞부분을 생략하면 사전순 목록 중간에 추가된 새 회의도 생략할 수 있다.
    # 확인된 예에서 RAN1#124b는 61개 회의 중 37번째였다.
    resume_by_identity = resume and not recreate
    if resume_by_identity:
        try:
            info = qdrant_manager.get_collection_info()
            print(f"  기존 포인트 수: {info['points_count']} (포인트 ID 대조로 재개)")
        except Exception:
            resume_by_identity = False  # 컬렉션이 없으면 처음부터


    # 3. 청크 로드 및 적재
    print("\n[3] 청크 로드 및 임베딩 생성")

    # 요청한 미팅의 파싱 산출 디렉토리가 모두 존재하는지 확인한다.
    # 디렉토리 누락은 빈 청크 목록과 구분해 오류로 종료한다.
    if meetings:
        present = {d.name for d in config.parsed_base.iterdir() if d.is_dir()}
        missing = [m for m in meetings if m not in present]
        if missing:
            print(f"  ❌ 파싱 산출에 없는 미팅: {missing}")
            print("     파싱 산출은 canonical 회의 ID 로 이름지어진다"
                  "(예: RAN5#84). FTP 폴더명(TSGR5_84_Ljubljana)이 아니다.")
            raise SystemExit(2)

    no_output: list[str] = []
    chunks = list(load_chunks_from_directory(config.parsed_base, meetings=meetings,
                                             no_output=no_output))
    if meetings:
        print(f"  대상 미팅: {meetings}")
    print(f"  총 청크 수: {len(chunks)}")
    # DECLARED_OWNER와 다른 회의에 배치된 문서의 모든 청크를 적재 전에 제외한다.
    # 같은 문서 번호에 서로 다른 회의 본문이 섞이지 않도록 전체 사본을 제외한다.
    input_count = len(chunks)
    # chunk_type 필터 적용 (header/body 재임베딩 시)
    if chunk_type in ("header", "body"):
        before = len(chunks)
        chunks = [c for c in chunks if c.get("chunkType") == chunk_type]
        print(f"  chunkType={chunk_type} 필터: {before} → {len(chunks)}")

    _accept_chunks(chunks, require_unique=False)
    chunks, misplaced = drop_misplaced(chunks)
    _accept_chunks(chunks, require_unique=True)
    if misplaced:
        # 지정 회의와 다른 위치에서 발견해 제외한 청크 수와 사례를 출력한다.
        print(f"  ⚠️  선언된 오배치 사본 {len(misplaced)}청크 제외 "
              f"— DECLARED_OWNER에 지정된 회의의 청크만 적재합니다(선언 = common/tdoc_ownership.py):")
        for line in misplaced[:10]:
            print(f"       {line}")
        if len(misplaced) > 10:
            print(f"       … 외 {len(misplaced) - 10}건")
    collisions = report_id_collisions(chunks)
    if collisions:
        # 같은 포인트 ID에 서로 다른 본문이 있어 덮어쓰기 가능성을 보고한다.
        print(f"  ⚠️  같은 point id에 서로 다른 회의의 다른 본문이 지정됨: {len(collisions)}건 "
              f"— 같은 ID는 마지막 upsert로 덮어씁니다. 지정 회의 확인은 게이트 52(check_vdb_tree_parity.py):")
        for line in collisions[:10]:
            print(f"       {line}")
        if len(collisions) > 10:
            print(f"       … 외 {len(collisions) - 10}건")
    if no_output:
        # 문서 디렉토리는 있지만 chunks.json이 없는 경우를 별도로 집계한다.
        print(f"  ⚠️  파싱 산출 없는 문서 {len(no_output)}건 (적재 대상에서 제외): "
              f"{', '.join(no_output[:5])}{' …' if len(no_output) > 5 else ''}")

    if recreate and no_output:
        raise FileNotFoundError("교체 대상 문서의 chunks.json이 없습니다")
    if input_count and not chunks:
        print("  [ERROR] 선택된 청크가 없습니다")
        return 1

    if recreate and meetings:
        # --meetings 는 증분 적재 선택이다. recreate 는 컬렉션(또는 chunkType 전체)을 지우므로
        # 함께 쓰면 선택하지 않은 회의의 포인트가 사라진다.
        print("  [ERROR] --meetings 와 --recreate 는 함께 쓸 수 없습니다. 기존 포인트를 지우지 않습니다.")
        return 1
    if not any(c["content"].strip() for c in chunks):
        print("  [ERROR] 본문이 있는 청크가 없습니다. 기존 포인트를 지우지 않습니다.")
        return 1
    if recreate and any(not c["content"].strip() for c in chunks):
        # 교체할 각 청크의 본문을 기존 세대 삭제 전에 확인한다.
        print("  [ERROR] 교체 입력에 본문이 빈 청크가 있습니다. 기존 포인트를 보존합니다.")
        return 1

    # --recreate 는 기존 세대를 새 세대로 바꾼다. 컬렉션 생성(create_collection)을 첫 배치의
    # 임베딩·포인트 구성 뒤로 미뤄, 모델을 여는 일이나 첫 입력의 임베딩이 실패하면 아무것도
    # 쓰지 않은 채 끝나게 한다. 컬렉션 생성 시 기존 포인트를 삭제하지 않는다.
    # in_place에서는 같은 ID를 upsert 즉시 덮어쓰고, 입력에 없는 ID는 적재 완료 후에만 삭제한다
    # (scripts/common/common/qdrant_generation.py).
    replace_pending = recreate
    if not replace_pending:
        qdrant_manager.create_collection(recreate=False, chunk_type=chunk_type)

    def _replace_before_first_upsert():
        nonlocal replace_pending
        if replace_pending:
            qdrant_manager.create_collection(recreate=True, chunk_type=chunk_type)
            replace_pending = False

    # 이미 존재하는 포인트 ID의 청크는 건너뛴다.
    existing_ids: set[int] = set()
    if resume_by_identity:
        existing_ids = qdrant_manager.existing_point_ids(
            [generate_point_id(c["tdocNumber"], c["chunkIndex"]) for c in chunks]
        )
        print(f"  이미 적재된 청크: {len(existing_ids)}/{len(chunks)}건 (포인트 ID 대조)")

    # 배치 처리
    total_points = 0  # 이번 실행에서 실제로 적재한 포인트
    batch_texts = []
    batch_chunks = []
    skipped = 0
    # 빈 본문과 임베딩 결과 누락은 각각 집계해 전체 입력 수와 대조한다.
    empty_dropped = 0   # 본문이 비어 임베딩할 것이 없던 청크
    embed_failed = 0    # 임베딩이 돌아오지 않은 청크
    # 절단 건수는 embed_local의 인코더별 누적 집계에서 적재 전후 차이로 계산한다.
    # tiktoken으로 별도 집계하면 실제 절단에 사용한 토크나이저의 결과와 다를 수 있다.
    truncated_before = TRUNCATED.get(config.encoder.key, 0)

    start_time = time.time()

    for chunk in chunks:
        if existing_ids and generate_point_id(
                chunk["tdocNumber"], chunk["chunkIndex"]) in existing_ids:
            skipped += 1
            continue

        content = chunk["content"]
        if not content.strip():
            empty_dropped += 1
            continue

        batch_texts.append(content)
        batch_chunks.append(chunk)

        # 배치 크기에 도달하면 처리
        if len(batch_texts) >= config.batch_size:
            points, failed = process_batch(
                embedding_client, batch_texts, batch_chunks
            )
            _replace_before_first_upsert()
            embed_failed += failed
            if points:  # 유효한 포인트가 있을 때만
                qdrant_manager.upsert_points(points)
                total_points += len(points)

            print(format_tdoc_progress(total=len(chunks), uploaded=total_points,
                                       existing=len(existing_ids), empty=empty_dropped,
                                       failed=embed_failed, elapsed=time.time() - start_time), flush=True)

            batch_texts = []
            batch_chunks = []

    # 남은 배치 처리
    if batch_texts:
        points, failed = process_batch(
            embedding_client, batch_texts, batch_chunks
        )
        _replace_before_first_upsert()
        embed_failed += failed
        if points:
            qdrant_manager.upsert_points(points)
            total_points += len(points)

    _replace_before_first_upsert()
    # --recreate 는 새 입력을 모두 적재했을 때만 기존 포인트를 정리한다. 임베딩 실패가 있거나
    # 적재한 포인트가 0이면 추가 삭제·교체를 중단하고 실패로 종료한다. 이미 반영한 upsert는 복구하지 않는다.
    replace_abandoned = False
    accounted_before_replace = total_points + skipped + empty_dropped + embed_failed
    if recreate:
        if embed_failed or empty_dropped or accounted_before_replace != len(chunks) or not qdrant_manager.upserted:
            qdrant_manager.abandon_replace()
            replace_abandoned = True
            print(f"  [ABORT] 새 세대가 완결되지 않아(적재 {len(qdrant_manager.upserted)}"
                  f" · 임베딩 실패 {embed_failed}) 추가 삭제와 컬렉션 교체를 중단합니다")
        else:
            replaced = qdrant_manager.finish_replace()
            print(f"  교체: {qdrant_manager.mode} — 지우거나 옮긴 점 {replaced}")
    if skipped > 0:
        print(f"  Resume: {skipped}개 청크 건너뜀")

    elapsed = time.time() - start_time

    # 4. 결과 확인
    print("\n[4] 적재 결과")
    print(f"  총 포인트: {total_points}")
    print(f"  소요 시간: {elapsed:.1f}초")
    if elapsed > 0 and total_points:
        print(f"  처리 속도: {total_points / elapsed:.3g} 포인트/초")

    # 컬렉션 정보 확인
    info = qdrant_manager.get_collection_info()
    collection_points = info['points_count']
    print(f"  컬렉션 포인트 수: {collection_points}")
    if empty_dropped:
        print(f"  본문이 빈 청크: {empty_dropped}개 (임베딩하지 않음)")
    n_truncated = TRUNCATED.get(config.encoder.key, 0) - truncated_before
    if n_truncated:
        print(f"  ⚠️  인코더 한도를 넘어 뒤가 잘린 청크 {n_truncated}개")
    if embed_failed:
        print(f"  ⚠️ 임베딩 결과가 없는 청크: {embed_failed}개")

    # 입력 청크 수가 적재·건너뜀·빈 본문·임베딩 실패 건수의 합과 같은지 검사한다.
    accounted = total_points + skipped + empty_dropped + embed_failed
    if accounted != len(chunks):
        print(f"  ⚠️ 입력·처리 청크 수 불일치: 입력 {len(chunks)} ≠ 적재 {total_points}"
              f" + 건너뜀 {skipped} + 빈 본문 {empty_dropped}"
              f" + 임베딩 실패 {embed_failed} = {accounted}")

    # Phase-10 §4.2: 파이프라인 메트릭 수집용
    print("##METRICS##" + json.dumps({
        "upserted_points": total_points,
        "skipped_points": skipped,
        "empty_dropped": empty_dropped,
        "truncated_points": n_truncated,
        "embed_failed": embed_failed,
        "input_chunks": len(chunks),
        "collection_total": collection_points,
    }))

    return 1 if embed_failed or replace_abandoned or accounted != len(chunks) else 0


def _accept_chunks(chunks: list[dict], *, require_unique: bool = True) -> None:
    """포인트 삭제 전에 청크 ID·본문·필수 필드의 형식을 검사한다."""
    seen_ids = set()
    seen_points = set()
    for chunk in chunks:
        if not isinstance(chunk, dict):
            raise ValueError("청크는 객체여야 합니다")
        if not isinstance(chunk.get("chunkId"), str) or not chunk["chunkId"].strip():
            raise ValueError("chunkId는 문자열이어야 합니다")
        if not isinstance(chunk.get("tdocNumber"), str) or not chunk["tdocNumber"].strip():
            raise ValueError("tdocNumber는 문자열이어야 합니다")
        index = chunk.get("chunkIndex")
        if not isinstance(index, int) or isinstance(index, bool) or index <= 0:
            raise ValueError("chunkIndex는 정수여야 합니다")
        if not isinstance(chunk.get("content", ""), str):
            raise ValueError("content는 문자열이어야 합니다")
        point = generate_point_id(chunk["tdocNumber"], index)
        if require_unique and (chunk["chunkId"] in seen_ids or point in seen_points):
            raise ValueError("Duplicate chunk or point identifier")
        seen_ids.add(chunk["chunkId"])
        seen_points.add(point)


def process_batch(
    embedding_client: EmbeddingClient,
    texts: list[str],
    chunks: list[dict]
) -> tuple[list[PointStruct], int]:
    """배치 임베딩 및 포인트 생성.

    두 번째 반환값은 임베딩 결과가 None이어서 포인트를 만들지 못한 청크 수다.
    호출자는 이 수를 전체 입력·처리 청크 수 대조에 사용한다.
    """

    # 임베딩 생성
    if len(texts) != len(chunks):
        raise ValueError("Text/chunk cardinality mismatch")
    embeddings = embedding_client.embed_texts(texts)
    if len(embeddings) != len(chunks):
        raise ValueError("Embedding/chunk cardinality mismatch")

    # 포인트 생성
    points = []
    failed = 0
    for chunk, embedding in zip(chunks, embeddings):
        if embedding is None:
            failed += 1
            continue

        point_id = generate_point_id(
            chunk["tdocNumber"],
            chunk["chunkIndex"]
        )

        # 페이로드 (메타데이터)
        payload = {
            "chunkId": chunk["chunkId"],
            "tdocNumber": chunk["tdocNumber"],
            "meetingId": chunk["meetingId"],
            "type": chunk["type"],
            "chunkIndex": chunk["chunkIndex"],
            "sectionTitle": chunk["sectionTitle"],
            "content": chunk["content"],
            "tokenCount": chunk["tokenCount"],
            "source": chunk["source"],
            "release": chunk["release"],
            "agendaItem": chunk["agendaItem"],
            "title": chunk["title"]
        }
        if "chunkType" in chunk:
            payload["chunkType"] = chunk["chunkType"]
        for key in ("registeredTitle", "coverSourceTitle", "sourceMetadataStatus", "bodySourceMetadata"):
            if key in chunk:
                payload[key] = chunk[key]

        points.append(PointStruct(
            id=point_id,
            vector=embedding,
            payload=payload
        ))

    return points, failed


# =============================================================================
# 증분 적재 (특정 TDoc만 upsert)
# =============================================================================

@_abandon_staging_on_error
def load_incremental(config: Config, tdoc_numbers: list[str]) -> int:
    """특정 TDoc만 증분 적재하고 입력·처리 실패 상태를 돌려준다."""
    print("=" * 70)
    print(f"Phase-6 증분 적재: {len(tdoc_numbers)}개 TDoc")
    print("=" * 70)

    total = 0
    input_count = 0
    skipped = 0
    empty_dropped = 0
    embed_failed = 0
    processing_errors = 0
    unconfirmed_points = 0
    missing_tdocs = 0
    missing_outputs = 0
    truncated_before = TRUNCATED.get(config.encoder.key, 0)

    def emit_metrics(collection_total=None):
        accounted = total + skipped + empty_dropped + embed_failed
        print("##METRICS##" + json.dumps({
            "upserted_points": total,
            "skipped_points": skipped,
            "empty_dropped": empty_dropped,
            "truncated_points": TRUNCATED.get(config.encoder.key, 0) - truncated_before,
            "embed_failed": embed_failed,
            "input_chunks": input_count,
            "collection_total": collection_total,
            "processing_errors": processing_errors,
            "unconfirmed_points": unconfirmed_points,
            "unaccounted_chunks": input_count - accounted,
            "missing_tdocs": missing_tdocs,
            "missing_outputs": missing_outputs,
        }))

    target_set = set(tdoc_numbers)
    no_output: list[str] = []
    accepted_output_tdocs: set[str] = set()
    try:
        # 빈 산출도 존재한 입력으로 센다. 산출이 없는 요청과 섞지 않는다.
        chunks = [c for c in load_chunks_from_directory(
            config.parsed_base, no_output=no_output,
            accepted_output_tdocs=accepted_output_tdocs,
            tdoc_numbers=target_set,
        ) if c["tdocNumber"] in target_set]
        input_count = len(chunks)
        missing_tdocs = len(target_set - accepted_output_tdocs)
        missing_outputs = sum(p.rsplit("/", 1)[-1] in target_set for p in no_output)
        if missing_tdocs or missing_outputs:
            print(f"  ❌ 요청 입력 누락: TDoc {missing_tdocs}건 · chunks.json {missing_outputs}건")
            emit_metrics()
            return 1
        _accept_chunks(chunks, require_unique=False)
        # 원본 선택이 비었는지 먼저 검사한다. 소유 회의 규칙으로 모두 제외된 입력은
        # 아래에서 정상적인 건너뛰기로 처리한다.
        if not any(chunk["content"].strip() for chunk in chunks):
            raise ValueError("선택한 문서에 본문이 있는 청크가 없습니다")
    except Exception as e:
        processing_errors += 1
        print(f"  ❌ 증분 입력 수용 실패: {e}")
        emit_metrics()
        return 1

    print(f"  대상 청크: {len(chunks)}개 ({len(target_set)}개 TDoc)")
    # 기존 소유 선택 정책은 유지하고 제외된 청크도 처리 계수에 남긴다.
    chunks, misplaced = drop_misplaced(chunks)
    skipped = len(misplaced)
    try:
        _accept_chunks(chunks)
    except Exception as e:
        processing_errors += 1
        print(f"  ❌ 증분 입력 수용 실패: {e}")
        emit_metrics()
        return 1
    if misplaced:
        print(f"  ⚠️  선언된 오배치 사본 {len(misplaced)}청크 제외 "
              f"— DECLARED_OWNER에 지정된 회의의 청크만 적재합니다(선언 = common/tdoc_ownership.py):")
        for line in misplaced[:10]:
            print(f"       {line}")
        if len(misplaced) > 10:
            print(f"       … 외 {len(misplaced) - 10}건")
    collisions = report_id_collisions(chunks)
    if collisions:
        print(f"  ⚠️  같은 point id에 서로 다른 회의의 다른 본문이 지정됨: {len(collisions)}건 "
              f"— 같은 ID는 마지막 upsert로 덮어씁니다. 지정 회의 확인은 게이트 52(check_vdb_tree_parity.py):")
        for line in collisions[:10]:
            print(f"       {line}")
        if len(collisions) > 10:
            print(f"       … 외 {len(collisions) - 10}건")

    pending_points = 0
    qdrant_manager = None
    try:
        embedding_client = EmbeddingClient(config)
        qdrant_manager = QdrantManager(config)
        qdrant_manager.create_collection(recreate=False)
        if not chunks:
            print("  ⚠️ 대상 청크가 없습니다.")
            info = qdrant_manager.get_collection_info()
            emit_metrics(info["points_count"])
            return 0

        for i in range(0, len(chunks), config.batch_size):
            batch = chunks[i:i + config.batch_size]
            texts = []
            kept = []
            for c in batch:
                content = c["content"].strip()
                if not content:
                    empty_dropped += 1
                    continue
                texts.append(content)
                kept.append(c)
            if texts:
                points, failed = process_batch(embedding_client, texts, kept)
                embed_failed += failed
                if points:
                    # 예외가 난 업서트는 실제 반영량을 알 수 없다. 성공 계수에 넣지 않는다.
                    pending_points = len(points)
                    qdrant_manager.upsert_points(points)
                    total += len(points)
                    pending_points = 0
        info = qdrant_manager.get_collection_info()
    except Exception as e:
        processing_errors += 1
        unconfirmed_points = pending_points
        print(f"  ❌ 증분 적재 처리 실패: {e}")
        emit_metrics()
        return 1
    finally:
        if qdrant_manager is not None:
            _close_qdrant_client(qdrant_manager)

    if empty_dropped or embed_failed:
        print(f"  본문이 빈 청크 {empty_dropped}개 · 임베딩 실패 {embed_failed}개")
    n_truncated = TRUNCATED.get(config.encoder.key, 0) - truncated_before
    if n_truncated:
        print(f"  ⚠️  인코더 한도를 넘어 뒤가 잘린 청크 {n_truncated}개")
    accounted = total + skipped + empty_dropped + embed_failed
    if accounted != input_count:
        print(f"  ❌ 입력·처리 청크 수 불일치: 입력 {input_count} ≠ 적재 {total}"
              f" + 건너뜀 {skipped} + 빈 본문 {empty_dropped}"
              f" + 임베딩 실패 {embed_failed} = {accounted}")
    status = 1 if embed_failed or accounted != input_count else 0
    if status:
        print(f"  ❌ 증분 적재 실패: 확인된 업서트 {total}개")
    else:
        print(f"\n  ✅ 증분 적재 완료: {total}개 포인트 upsert")
    print(f"  컬렉션 총 포인트: {info['points_count']}")
    emit_metrics(info["points_count"])
    return status


# =============================================================================
# CLI
# =============================================================================

def main():
    parser = argparse.ArgumentParser(description="Phase-6 Qdrant 적재")
    parser.add_argument(
        "--collection",
        default="ran5_tdoc_chunks",
        help="Qdrant 컬렉션 이름 (기본: ran5_tdoc_chunks)"
    )
    parser.add_argument(
        "--recreate",
        action="store_true",
        help="새 입력을 적재하고 완료 후 이번 입력의 ID에 없는 기존 포인트를 삭제합니다"
    )
    parser.add_argument(
        "--chunk-type",
        choices=["all", "header", "body"],
        default="all",
        help="재임베딩 대상 chunk type (기본: all). "
             "header/body 는 chunkType 필드가 그 값인 청크만 삭제/적재한다. "
             "이 단계의 파서는 chunkType 을 만들지 않으므로 파서 출력에 쓰면 "
             "선택이 비어 삭제 전에 실패한다."
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="기존 진행 상태에서 재개"
    )
    parser.add_argument(
        "--input",
        default=None,
        help="파싱된 chunks.json 경로 (미지정시 WG에 따라 자동 설정)"
    )
    parser.add_argument("--wg", type=str, default=DEFAULT_WG, help=f"Working Group (기본: {DEFAULT_WG})")
    parser.add_argument(
        "--tdocs",
        default=None,
        help="증분 적재: 특정 TDoc만 적재 (쉼표 구분, 예: R5-255500,R5-255501). "
             "선택 폴더만 읽어 같은 ID를 upsert하며, 재청킹으로 사라진 옛 ID는 남긴다. "
             "삭제를 포함한 결과 비교는 등록된 새 시험 컬렉션에서 먼저 확인."
    )

    parser.add_argument(
        "--meetings",
        default=None,
        help="미팅 단위 증분 적재 (쉼표 구분, 예: RAN5#110). "
             "Phase-10 Task 4에서 사용. 전수 스캔 대신 대상 미팅만 로드."
    )

    args = parser.parse_args()
    if args.tdocs and (args.recreate or args.resume or args.meetings or args.chunk_type != "all"):
        parser.error("--tdocs cannot combine with --recreate/--resume/--meetings/--chunk-type")

    meetings_list = args.meetings.split(",") if args.meetings else None

    parsed_path = Path(args.input) if args.input else get_parsed_base(args.wg)
    config = Config(
        collection_name=args.collection,
        parsed_base=parsed_path
    )

    if args.tdocs:
        # 증분 적재: 특정 TDoc만
        return load_incremental(config, args.tdocs.split(","))
    else:
        return load_to_qdrant(config, recreate=args.recreate, resume=args.resume,
                       meetings=meetings_list, chunk_type=args.chunk_type)


if __name__ == "__main__":
    sys.exit(main())
