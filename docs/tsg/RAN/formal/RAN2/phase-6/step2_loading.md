# Phase-6 Step-2: Qdrant Loading

## 개요

파싱된 청크에 Neo4j 메타데이터를 추가하고, 로컬 인코더로 임베딩 생성 후 Qdrant에 적재한다.

## 메타데이터 붙이기

RAN2 Neo4j(bolt 7688)에서 TDoc 메타데이터를 읽어 `chunks.json` 에 붙인다. `NEO4J_URI` 가 설정돼 있으면 그 주소를 쓴다.

```bash
python3 scripts/tsg/RAN/formal/RAN2/phase-6/metadata/01_enrich_metadata.py
```

마지막 실행 기록(`vectordb/parsed/tdocs/RAN2/metadata_enrich_report.json`)은 처음 적재할 때의 것이다. Phase-10 으로 더한 회의 3개는 들어 있지 않다.

| 항목 | 값 |
|------|-----|
| 대상 파일 | 116,114 |
| 새로 채운 파일 | 23,889 |
| 이미 다 있던 파일 | 88,859 |
| Neo4j 에서 찾지 못한 파일 | 3,366 (주로 RAN2#101bis, #131bis) |

---

## 임베딩과 Qdrant 적재

```bash
python3 scripts/tsg/RAN/formal/RAN2/phase-6/qdrant/02_load_qdrant.py --collection ran2_tdoc_chunks --recreate
```

[Step-3의 메타데이터 필터 검사](step3_validation.md#level-3-메타데이터-필터)를 실행하면 `logs/tsg/RAN/formal/RAN2/phase-6/level3_filter_validation.json`의 `coverage.total_documents`에 그 실행 시점의 컬렉션 포인트 수가 기록된다. 결과 파일의 실행 시각을 함께 확인한다.

### 설정

| 항목 | 값 |
|------|-----|
| 임베딩 모델 | BAAI/bge-m3 (이 호스트의 GPU) |
| 벡터 차원 | 1024 |
| 적재 묶음 | 128 청크 (GPU 미세배치 4) |
| 입력 한도 | 8,192 토큰. 넘는 청크는 적재 직전에 잘리고, 적재기가 잘린 수를 출력한다 |
| 컬렉션 | ran2_tdoc_chunks (Cosine 거리) |

> 배치 대기 시간은 임베딩 계산 시간에 대기 비율을 곱한 값입니다. 기본 비율은 CPU 0, CUDA 0.5이며 `SPECTRA_GPU_REST`로 조정합니다. 파일 읽기와 업로드 시간은 별도로 계산합니다.

### 인덱스

메타데이터 필터용 KEYWORD 인덱스:
- tdocNumber, meetingId, type, sectionTitle, release, agendaItem, chunkId, source

---

## TDoc 선택 적재와 재청킹 결과 비교

`--tdocs`는 폴더의 TDoc 번호로 먼저 선택하므로 비대상 JSON은 열지 않는다. 같은 번호가 여러 회의에 있으면 기존 소유 회의 선택 규칙을 적용한다. 요청 문서의 JSON이 손상되었거나 문서·산출 파일이 없으면 DB 쓰기 전에 실패한다. 선택 입력의 청크가 없거나 본문이 전부 공백이면 모델·DB 객체를 만들기 전에 실패한다. 유효한 본문이 선언된 소유 회의 규칙에 따라 전부 제외된 경우는 정상적인 건너뛰기로 구분한다.

선택 적재는 같은 ID를 upsert한다. 재청킹으로 없어진 청크의 이전 포인트는 남으므로 새 시험 컬렉션에서 결과를 먼저 비교한다. `--tdocs`는 `--recreate`, `--resume`, `--meetings`, `--chunk-type`과 별도로 사용한다.

[임베딩 등록 안내](../../../../../common/process/internal_embedding_guide.md#3-추가-모델과-컬렉션-등록)에 따라 새 인코더 키와 `ran2_tdoc_trial_chunks`를 등록한 프로필을 먼저 준비한다. 같은 모델로 청킹만 비교할 때에는 현재 모델의 이름·고정 commit·차원·토큰 한도를 새 키에 동일하게 선언한다. 아래 프로필 경로와 TDoc 번호를 실제 준비한 값으로 바꾸고, 시험 컬렉션 이름이 Qdrant에서 사용 중이지 않은지 확인한다. `PY`는 설치한 Python의 절대 경로를 사용한다.

```bash
SPECTRA_EMBEDDING_CONFIG="$PWD/logs/common/embeddings/tdoc-trial-profile.json" \
  "$PY" -B scripts/tsg/RAN/formal/RAN2/phase-6/qdrant/02_load_qdrant.py \
  --collection ran2_tdoc_trial_chunks --tdocs R2-2500001
```

시험 컬렉션의 청크 ID·본문·검색 결과·KG 연결을 대조한다. 한 문서만 넣은 컬렉션은 그 문서의 비교용이다. 검색 경로를 전환하려면 필요한 자료 범위를 모두 적재하고 검증한 뒤 기존 컬렉션과 설정을 보관한 상태에서 변경한다. 이 명령은 기존 컬렉션의 이전 포인트를 삭제하거나 검색 경로를 자동 전환하지 않는다.

## 인프라

| 서비스 | 포트 | 컨테이너 | 스토리지 |
|--------|------|---------|---------|
| Qdrant | 6333 | qdrant | Docker named volume (선언 = `scripts/common/infra/qdrant/docker-compose.yml`) |
| Neo4j RAN2 | 7688 (bolt), 7475 (http) | neo4j-tdoc-ran2 | 기존 영구 경로 |
