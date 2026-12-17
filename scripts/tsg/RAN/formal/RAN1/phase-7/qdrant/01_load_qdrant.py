#!/usr/bin/env python3
"""01_load_qdrant.py — TS Section Qdrant 적재

Spec: docs/tsg/RAN/formal/RAN1/phase-7/design-spec/tdoc_vectordb_specs(TS).md §3.8
- chunks.json 로드 → 임베딩 생성 → Qdrant ran1_ts_sections 컬렉션에 적재
- 임베딩: 컬렉션 선언(scripts/common/common/embedding_registry.py)이 정하는
         벡터 공간. 로컬 전용이다 — 외부 임베딩 API 는 쓰지 않는다.
- 컬렉션: ran1_ts_sections, Cosine distance
- 페이로드 인덱스: specNumber, level, sectionNumber, parentSectionId

Ontology: Section과 청크 ID 및 등록된 인코더 설정을 보존한다.
Cycle: 파서 출력 청크 → 로컬 임베딩 → 동일 본문의 payload와 토큰 수 적재.
배경: 저장할 본문 자체로 토큰 수를 계산해 적재 입력과 일치시킨다.
사용: python3 -B 01_load_qdrant.py [--recreate] [--resume]
LLM 호출: 없음. 임베딩은 선언한 로컬 모델을 사용한다.

Input:  vectordb/parsed/ts/RAN1/{specNumber}/chunks.json
Output: Qdrant ran1_ts_sections 컬렉션

사용법:
    python3 01_load_qdrant.py [--recreate] [--resume]
"""

import json
import hashlib
import argparse
import functools
import time
from pathlib import Path
from dataclasses import dataclass

from dotenv import load_dotenv

# .env 로드
PROJECT_ROOT = Path(__file__).resolve().parents[7]
load_dotenv(PROJECT_ROOT / ".env")

from qdrant_client import QdrantClient
from qdrant_client.http import models
from qdrant_client.http.models import Distance, VectorParams, PointStruct
import sys

# 임베딩 입력 한도는 토큰 단위다. 모든 WG가 scripts/common/common의 공통 청커를 사용한다.
_SCRIPTS_COMMON = PROJECT_ROOT / "scripts" / "common"
if str(_SCRIPTS_COMMON) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_COMMON))
from common import qdrant_generation  # noqa: E402
from common.chunker import count_tokens  # noqa: E402
from common.embedding_progress import EmbeddingProgress  # noqa: E402
from common.embedding_registry import (  # noqa: E402
    embed_local,
    encoder_for,
    local_encoder_for,
    load_local_encoder,
)
from common.gpu_duty import rest_ratio, rested  # noqa: E402
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse


# 대량 업서트에도 응답을 기다릴 수 있도록 적재기와 release 적재기의 제한을 맞춘다.
QDRANT_TIMEOUT = 120


def _with_retry(fn, *a, **kw):
    """이 적재기의 대기 한도와 시간 함수를 공통 재시도에 전달한다."""
    from common.qdrant_retry import call_with_retry
    return call_with_retry(fn, a, kw, max_wait=QDRANT_TIMEOUT, sleep=time.sleep)


# =============================================================================
# 설정
# =============================================================================

@dataclass
class Config:
    """설정 (Phase-6 패턴 재활용)"""
    # Qdrant
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    collection_name: str = "ran1_ts_sections"

    # 임베딩 (Phase-6 동일)


    # 적재 묶음과 모델의 encode 미세 배치는 별도 설정이다.
    # __post_init__은 로컬 인코더에 128·4, 원격 인코더에 30·30을 기본값으로 적용한다.
    batch_size: int = 0         # 0 = 등록된 인코더의 provider별 기본값
    encode_batch_size: int = 0  # 0 = 등록된 인코더의 provider별 기본값

    # 경로
    parsed_base: Path = PROJECT_ROOT / "vectordb" / "parsed" / "ts" / "RAN1"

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
# 임베딩 클라이언트 (Phase-6 동일 패턴)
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
        def encode():
            return embed_local(self.config.encoder, texts,
                               batch_size=self.config.encode_batch_size)
        progress = getattr(self, "progress", None)
        if progress is None:
            return rested(encode)
        try:
            return progress.embed(texts, encode, around=rested, rest_ratio=rest_ratio(),
                                  initialize=lambda: load_local_encoder(self.config.encoder))
        except BaseException:
            print("  " + progress.format_line(), flush=True)
            raise


# 이번 실행이 생성한 임시 컬렉션 관리자. 예외 시 등록된 관리자로 삭제를 시도한다.
_STAGING_OPEN: list = []


def _abandon_staging_on_error(load):
    """적재 예외(SystemExit·KeyboardInterrupt 포함) 시 교체 시작 전의 임시 컬렉션 삭제를 시도하고 예외를 다시 전달한다.

    정상 경로의 abandon_replace 는 적재 루프가 끝까지 돈 뒤에만 불리므로, 루프 도중의 예외는
    일부 입력만 적재된 임시 컬렉션을 남길 수 있다. 정리 시 원 컬렉션은 추가로 수정하지 않는다.
    주의: 옮기기(promote)가 시작된 뒤에는 abandon_replace 가 임시 컬렉션을 지우지 않는다 — 원
    컬렉션이 이미 지워졌을 수 있어 임시 컬렉션이 새 입력을 저장한 유일한 컬렉션이다.
    주의: 프로세스가 강제 종료(SIGKILL · OOM)되면 이 정리도 돌지 않는다. 남은 임시 컬렉션은 다음
    --recreate 가 다시 임시 컬렉션을 고를 때 prepare_staging 이 지운다.
    """
    @functools.wraps(load)
    def run(*args, **kwargs):
        import sys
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
            active_error = sys.exc_info()[0] is not None
            owned = _STAGING_OPEN[start:]
            del _STAGING_OPEN[start:]
            close_error = None
            for manager in owned:
                try:
                    close = getattr(manager, "close", None)
                    if close is not None:
                        close()
                except BaseException as error:
                    close_error = close_error or error
            if close_error is not None and not active_error:
                raise close_error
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
        self.upserted: set = set()        # 이번 실행이 적재한 ID. 교체 완료 후에도 유지할 포인트 집합이다.
        self.promoting = False            # 원 컬렉션 교체를 시작하면 임시 컬렉션의 추가 삭제를 막는다.
        _STAGING_OPEN.append(self)

    def close(self):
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
        name = self.config.collection_name
        exists = any(c.name == name for c in self.client.get_collections().collections)
        if not exists:
            self._create(name)
            if recreate:
                self.mode = qdrant_generation.ABSENT
                self.replace_chunk_type = chunk_type
            return
        if not recreate:
            print(f"  기존 컬렉션 사용: {name}")
            return
        self.mode = qdrant_generation.plan_replace(
            self.client, name, self.config.embedding_dim, Distance.COSINE)
        self.replace_chunk_type = chunk_type
        if self.mode == qdrant_generation.IN_PLACE:
            self._index(name)
            print(f"  새 입력을 덮어쓴 뒤 이번 실행의 ID에 없는 기존 포인트를 삭제합니다: {name} (chunkType={chunk_type})")
            return
        if chunk_type in ("header", "body"):
            raise RuntimeError(
                f"{name}: 벡터 설정이 달라 chunkType={chunk_type} 부분 교체를 할 수 없다"
                " — 기존 컬렉션을 바꾸지 않는다(--chunk-type all 로 전체를 교체한다)")
        # 주의: prepare_staging 이 임시 컬렉션 생성·색인 실패 시에도 삭제를 시도하도록, 부르기 전에
        # 임시 컬렉션 이름을 먼저 저장하고 이번 실행의 정리 대상에 등록한다.
        self.name = qdrant_generation.staging_name(name)
        self.name = qdrant_generation.prepare_staging(
            self.client, name, self._create, call=_with_retry)
        print(f"  벡터 설정이 달라 임시 컬렉션에 적재한 뒤 원 이름으로 옮긴다: {self.name}")

    def finish_replace(self) -> int:
        """--recreate 의 마지막 단계. 새 입력을 모두 적재한 뒤에만 부른다.

        in_place 면 이번 실행이 올린 id 밖의 점을 지우고, staging 이면 임시 컬렉션을 원
        이름으로 옮긴다. 지우거나 옮긴 점 수를 돌려준다.
        """
        name = self.config.collection_name
        if self.mode == qdrant_generation.IN_PLACE:
            scope = None
            if self.replace_chunk_type in ("header", "body"):
                scope = models.Filter(must=[models.FieldCondition(
                    key="chunkType", match=models.MatchValue(value=self.replace_chunk_type))])
            return qdrant_generation.prune_outside(
                self.client, name, self.upserted, scroll_filter=scope, call=_with_retry)
        if self.mode == qdrant_generation.STAGING:
            self.promoting = True
            moved = qdrant_generation.promote_staging(
                self.client, self.name, name, self._create,
                expected=len(self.upserted), call=_with_retry)
            self.name = name
            return moved
        return 0

    def abandon_replace(self) -> None:
        """교체 시작 전의 임시 컬렉션을 삭제한다. in_place에 이미 반영된 포인트는 복구하지 않는다."""
        name = self.config.collection_name
        # 주의: promote_staging 은 원 컬렉션을 먼저 지우고 옮기므로, 옮기기가 시작된 뒤의 임시
        # 컬렉션은 새 입력을 저장한 유일한 컬렉션일 수 있다. 그때는 삭제하지 않고 보존한다.
        if self.mode == qdrant_generation.STAGING and self.name != name and not self.promoting:
            _with_retry(self.client.delete_collection, self.name)
            self.name = name

    def _create(self, name: str):
        print(f"  컬렉션 생성: {name}")
        self.client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(
                size=self.config.embedding_dim,
                distance=Distance.COSINE
            )
        )
        self._index(name)

    def _index(self, name: str):
        """페이로드 인덱스를 만든다. 이미 있는 인덱스에 다시 불러도 된다."""
        # Spec §3.8: 페이로드 인덱스 (필터링용)
        print("  인덱스 생성...")
        for field in ["specNumber", "sectionNumber", "parentSectionId", "sectionId"]:
            self.client.create_payload_index(
                collection_name=name,
                field_name=field,
                field_schema=models.PayloadSchemaType.KEYWORD
            )

        # level은 정수 인덱스
        self.client.create_payload_index(
            collection_name=name,
            field_name="level",
            field_schema=models.PayloadSchemaType.INTEGER
        )

        print("  컬렉션 및 인덱스 생성 완료")

    def upsert_points(self, points: list[PointStruct]):
        """포인트 적재"""
        if points:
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

        재개 시 이미 존재하는 포인트 ID를 확인한다. point id는 chunkId로 계산하므로
        입력을 나열한 순서와 무관하다.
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

# ts-parser/05_parse_release_sections.py 가 release_groups.json 을 두는 계획 폴더다.
# 그 계획은 02_load_release_points.py 의 입력이고 이 적재기의 문서 폴더가 아니므로 이름으로 뺀다.
# 다른 폴더에 chunks.json 이 없으면 그대로 no_output 으로 센다.
RELEASE_PLAN_DIR = "release-aware"


def load_all_chunks(base_path: Path, no_output: list[str] | None = None) -> list[dict]:
    """모든 chunks.json에서 청크 로드.

    구조: base_path/{specNumber}/chunks.json
    """
    all_chunks = []

    for spec_dir in sorted(base_path.iterdir()):
        if not spec_dir.is_dir() or spec_dir.name == RELEASE_PLAN_DIR:
            continue

        chunks_file = spec_dir / "chunks.json"
        if not chunks_file.exists():
            if no_output is not None:
                no_output.append(spec_dir.name)
            continue

        with open(chunks_file, 'r', encoding='utf-8') as f:
            data = json.load(f)

        # Phase-7 01 과 Phase-11 ts_vdb 가 같은 `save_chunks` 로 쓴다(specNumber · release · sourceFiles · chunks).
        if not isinstance(data, dict) or not isinstance(data.get("chunks"), list):
            raise ValueError("chunks는 객체의 목록이어야 합니다")
        if not isinstance(data.get("specNumber"), str):
            raise ValueError("specNumber는 문자열이어야 합니다")
        chunks, spec_number = data["chunks"], data["specNumber"]

        for chunk in chunks:
            chunk["specNumber"] = spec_number
            all_chunks.append(chunk)

    return all_chunks


def generate_point_id(chunk_id: str) -> int:
    """chunkId → Qdrant 포인트 ID (64비트 정수)"""
    hash_obj = hashlib.md5(chunk_id.encode())
    return int(hash_obj.hexdigest()[:16], 16)


def _accept_chunks(chunks: list[dict]) -> None:
    """포인트 삭제 전에 선택된 청크의 ID·본문·필수 필드·중복 여부를 검사한다."""
    required = ('chunkId', 'chunkIndex', 'level', 'sectionId', 'sectionNumber', 'sectionTitle', 'specNumber', 'text', 'totalChunks')
    seen_ids, seen_points = set(), set()
    for chunk in chunks:
        if not isinstance(chunk, dict):
            raise ValueError("청크는 객체여야 합니다")
        if not isinstance(chunk.get("chunkId"), str) or not chunk["chunkId"].strip():
            raise ValueError("chunkId는 비어 있지 않은 문자열이어야 합니다")
        text = chunk.get("text", "")
        if not isinstance(text, str):
            raise ValueError("text는 문자열이어야 합니다")
        if not isinstance(chunk.get("specNumber"), str):
            raise ValueError("specNumber는 문자열이어야 합니다")
        point_id = generate_point_id(chunk["chunkId"])
        if chunk["chunkId"] in seen_ids or point_id in seen_points:
            raise ValueError("선택된 청크의 chunkId 또는 point id가 중복됩니다")
        seen_ids.add(chunk["chunkId"])
        seen_points.add(point_id)
        if text.strip() and any(key not in chunk for key in required):
            raise ValueError("선택된 청크의 필수 페이로드 필드가 없습니다")


def process_batch(
    embedding_client: EmbeddingClient,
    texts: list[str],
    chunks: list[dict]
) -> tuple[list[PointStruct], int]:
    """배치 임베딩 → PointStruct 리스트 생성"""
    if len(texts) != len(chunks):
        raise ValueError(f"본문/청크 수 불일치: {len(texts)} / {len(chunks)}")
    embeddings = embedding_client.embed_texts(texts)
    if len(embeddings) != len(chunks):
        raise ValueError(f"임베딩/청크 수 불일치: {len(embeddings)} / {len(chunks)}")

    points = []

    failed = 0
    for chunk, embedding in zip(chunks, embeddings):
        if embedding is None:
            failed += 1
            continue

        point_id = generate_point_id(chunk["chunkId"])

        # Spec §3.3: 메타데이터 페이로드
        payload = {
            "chunkId": chunk["chunkId"],
            "sectionId": chunk["sectionId"],
            "specNumber": chunk["specNumber"],
            "sectionNumber": chunk["sectionNumber"],
            "sectionTitle": chunk["sectionTitle"],
            "level": chunk["level"],
            "parentSectionId": chunk.get("parentSectionId", ""),
            "chunkIndex": chunk["chunkIndex"],
            "totalChunks": chunk["totalChunks"],
            "text": chunk["text"],
            "tokenCount": count_tokens(chunk["text"]),
        }
        if "sourceContext" in chunk:
            payload["sourceContext"] = chunk["sourceContext"]
        if "chunkType" in chunk:
            payload["chunkType"] = chunk["chunkType"]

        points.append(PointStruct(
            id=point_id,
            vector=embedding,
            payload=payload
        ))

    return points, failed


# =============================================================================
# 메인 로직
# =============================================================================

@_abandon_staging_on_error
def load_to_qdrant(config: Config, recreate: bool = False, resume: bool = False,
                   chunk_type: str = "all") -> int:
    """Qdrant 적재 메인 함수.

    chunk_type: "all"/"header"/"body". header/body 지정 시 해당 chunkType만 적재.
    """
    print("=" * 60)
    print("Phase-7 Step-2: TS Section Qdrant Loading")
    print("=" * 60)
    print(f"  컬렉션: {config.collection_name}")
    print(f"  임베딩: {config.embedding_model} ({config.embedding_dim}d)")
    print(f"  입력: {config.parsed_base}")
    print(f"  Chunk Type: {chunk_type}")
    print("=" * 60)

    # 1. 청크 로드
    print("\n[1] 청크 로드")
    no_output: list[str] = []
    chunks = load_all_chunks(config.parsed_base, no_output=no_output)
    if recreate and no_output:
        raise FileNotFoundError("교체 대상 문서의 chunks.json이 없습니다")
    print(f"  총 청크: {len(chunks)}")

    # chunk_type 필터 적용 (header/body 재임베딩 시)
    if chunk_type in ("header", "body"):
        before = len(chunks)
        chunks = [c for c in chunks if c.get("chunkType") == chunk_type]
        print(f"  chunkType={chunk_type} 필터: {before} → {len(chunks)}")
        if before and not chunks:
            print("  [ERROR] 선택된 청크가 없습니다")
            return 1

    _accept_chunks(chunks)
    if not chunks:
        print("  [ERROR] 청크가 없습니다. 01_parse_ts_sections.py를 먼저 실행하세요.")
        return 1

    if not any(c.get("text", "").strip() for c in chunks):
        print("  [ERROR] 임베딩할 본문이 없습니다.")
        return 1

    if recreate and any(not c.get("text", "").strip() for c in chunks):
        # 교체 입력에 빈 본문 청크가 하나라도 있으면 컬렉션을 생성하거나 수정하기 전에 종료한다.
        print("  [ERROR] 빈 본문 청크가 교체 입력에 포함되어 있습니다. 기존 포인트를 지우지 않습니다.")
        return 1

    # 2. 클라이언트 초기화
    print("\n[2] 클라이언트 초기화")
    try:
        embedding_client = EmbeddingClient(config)
        print(f"  임베딩 클라이언트 OK — {config.embedding_model}"
              f" ({config.embedding_dim}d, {config.encoder.provider})")
    except ValueError as e:
        print(f"  [ERROR] {e}")
        return 1

    try:
        qdrant_manager = QdrantManager(config)
        print("  Qdrant 클라이언트 OK")
    except Exception as e:
        print(f"  [ERROR] Qdrant 연결 실패: {e}")
        return 1

    # 3. 컬렉션 설정
    print("\n[3] 컬렉션 설정")
    # 재개할 때는 chunkId로 계산한 포인트 ID가 이미 존재하는지 확인한다.
    #
    # 기존 포인트 수만큼 입력 목록 앞부분을 생략하면, 사전순 목록 중간에 추가된 새 청크도
    # 생략할 수 있다. chunkId로 계산한 포인트 ID를 조회해 실제 존재하는 청크만 건너뛴다.
    resume_by_identity = resume and not recreate
    if resume_by_identity:
        try:
            info = qdrant_manager.get_collection_info()
            print(f"  기존 포인트 수: {info['points_count']} (포인트 ID 대조로 재개)")
        except Exception:
            resume_by_identity = False  # 컬렉션이 없으면 처음부터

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

    # Spec별 통계
    spec_counts = {}
    for c in chunks:
        spec = c["specNumber"]
        spec_counts[spec] = spec_counts.get(spec, 0) + 1
    for spec, count in sorted(spec_counts.items()):
        print(f"    {spec}: {count} chunks")

    # 4. 임베딩 + 적재
    print("\n[4] 임베딩 생성 및 적재")
    total_loaded = 0
    batch_texts = []
    batch_chunks = []
    start_time = time.time()

    # 이미 존재하는 포인트 ID의 청크는 건너뛴다.
    # 주의: ID만 확인하므로 같은 chunkId의 본문이나 payload가 바뀌어도 기존 벡터·payload
    # 그대로 건너뛴다. 바뀐 점은 먼저 지우고(payload 만 바뀐 점은 set_payload 로 맞추고) 이 경로로 채운다.
    existing_ids: set[int] = set()
    if resume_by_identity:
        existing_ids = qdrant_manager.existing_point_ids(
            [generate_point_id(c["chunkId"]) for c in chunks]
        )
        print(f"  이미 적재된 청크: {len(existing_ids)}/{len(chunks)}건 (포인트 ID 대조)")
    skipped = 0
    # 빈 본문과 임베딩 누락도 각각 집계해 전체 입력 청크 수와 대조한다.
    empty_dropped = 0   # 본문이 비어 임베딩할 것이 없던 청크
    embed_failed = 0    # 임베딩이 돌아오지 않은 청크

    progress = EmbeddingProgress(chunks, existing_ids=existing_ids,
                                 point_id=lambda c: generate_point_id(c["chunkId"]),
                                 text_of=lambda c: c.get("text", ""),
                                 report=lambda line: print("  " + line, flush=True))
    embedding_client.progress = progress
    print("  " + progress.format_line(), flush=True)

    for chunk in chunks:
        if existing_ids and generate_point_id(chunk["chunkId"]) in existing_ids:
            skipped += 1
            continue

        text = chunk.get("text", "").strip()
        if not text:
            empty_dropped += 1
            continue

        batch_texts.append(text)
        batch_chunks.append(chunk)

        if len(batch_texts) >= config.batch_size:
            points, failed = process_batch(embedding_client, batch_texts, batch_chunks)
            _replace_before_first_upsert()
            embed_failed += failed
            if points:
                progress.upload(points, lambda: qdrant_manager.upsert_points(points))
                total_loaded += len(points)
            print("  " + progress.format_line(), flush=True)
            batch_texts = []
            batch_chunks = []

    # 남은 배치
    if batch_texts:
        points, failed = process_batch(embedding_client, batch_texts, batch_chunks)
        _replace_before_first_upsert()
        embed_failed += failed
        if points:
            progress.upload(points, lambda: qdrant_manager.upsert_points(points))
            total_loaded += len(points)

    print("  " + progress.format_line(), flush=True)
    _replace_before_first_upsert()
    # --recreate 는 새 입력을 모두 적재했을 때만 기존 포인트를 정리한다. 임베딩 실패가 있거나
    # 적재한 포인트가 0이면 추가 삭제·교체를 중단하고 실패로 종료한다. 이미 반영한 upsert는 복구하지 않는다.
    replace_abandoned = False
    if recreate:
        if (embed_failed or empty_dropped or not qdrant_manager.upserted
                or total_loaded + skipped + empty_dropped + embed_failed != len(chunks)):
            qdrant_manager.abandon_replace()
            replace_abandoned = True
            print(f"  [ABORT] 새 세대가 완결되지 않아(적재 {len(qdrant_manager.upserted)}"
                  f" · 임베딩 실패 {embed_failed}) 추가 삭제와 컬렉션 교체를 중단합니다")
        else:
            replaced = qdrant_manager.finish_replace()
            print(f"  교체: {qdrant_manager.mode} — 지우거나 옮긴 점 {replaced}")
    elapsed = time.time() - start_time

    # 5. 결과 확인
    print("\n[5] 적재 결과")
    print(f"  적재 포인트: {total_loaded} (신규)")
    print(f"  건너뛴 청크: {skipped} (포인트 ID가 이미 존재함)")
    if empty_dropped:
        print(f"  본문이 빈 청크: {empty_dropped} (임베딩하지 않음)")
    if embed_failed:
        print(f"  ⚠️ 임베딩 결과가 없는 청크: {embed_failed}")
    # 입력 청크 수가 적재·건너뜀·빈 본문·임베딩 실패 건수의 합과 같은지 검사한다.
    accounted = total_loaded + skipped + empty_dropped + embed_failed
    if accounted != len(chunks):
        print(f"  ⚠️ 입력·처리 청크 수 불일치: 입력 {len(chunks)} ≠ "
              f"적재 {total_loaded} + 건너뜀 {skipped} + 빈 본문 "
              f"{empty_dropped} + 임베딩 실패 {embed_failed} = {accounted}")
    print(f"  소요 시간: {elapsed:.1f}초")
    if elapsed > 0:
        print(f"  처리 속도: {total_loaded / elapsed:.1f} 포인트/초")

    try:
        info = qdrant_manager.get_collection_info()
        print(f"  컬렉션 포인트: {info['points_count']}")
    except Exception as e:
        print(f"  [WARN] 컬렉션 정보 조회 실패: {e}")
        return 1

    return 1 if embed_failed or replace_abandoned or accounted != len(chunks) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase-7 TS Section Qdrant 적재")
    parser.add_argument(
        "--collection", default="ran1_ts_sections",
        help="Qdrant 컬렉션 이름 (기본: ran1_ts_sections)"
    )
    parser.add_argument(
        "--recreate", action="store_true",
        help="새 입력을 적재하고 완료 후 이번 입력의 ID에 없는 기존 포인트를 삭제합니다"
    )
    parser.add_argument(
        "--chunk-type", choices=["all", "header", "body"], default="all",
        help="재임베딩 대상 chunk type (기본: all). "
             "header/body 는 chunkType 필드가 그 값인 청크만 삭제/적재한다. "
             "이 단계의 파서는 chunkType 을 만들지 않으므로 파서 출력에 쓰면 "
             "선택이 비어 삭제 전에 실패한다."
    )
    parser.add_argument(
        "--resume", action="store_true",
        help="기존 진행 상태에서 재개"
    )

    args = parser.parse_args()

    config = Config(collection_name=args.collection)
    return load_to_qdrant(config, recreate=args.recreate, resume=args.resume,
                   chunk_type=args.chunk_type)


if __name__ == "__main__":
    sys.exit(main())
