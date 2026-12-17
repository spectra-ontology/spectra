# Phase-6 Step-2: Qdrant Loading

## 개요

파싱된 청크를 임베딩하여 Qdrant Vector DB에 적재한다.

## 메타데이터 붙이기

### 목적
- Neo4j KG 의 메타데이터를 chunks.json 에 추가
- source, release, agendaItem, title, type 필드

### 스크립트
```bash
python3 scripts/tsg/RAN/formal/RAN1/phase-6/metadata/01_enrich_metadata.py
```

### 결과

이전에 남긴 메타데이터 보강 실행 기록(`vectordb/parsed/tdocs/RAN1/metadata_enrich_report.json`)은 다음과 같다. 후속 구축·조회 때 남긴 집계는 [README](README.md#지금-상태)에 있다.

| 항목 | 값 |
|------|-----|
| 대상 파일 | 116,102 |
| 새로 채운 파일 | 36,919 |
| 이미 다 있던 파일 | 79,157 |
| Neo4j 에서 찾지 못한 파일 | 26 |

이전 조회 당시 컬렉션(`ran1_tdoc_chunks`)의 TDoc 119,377개 가운데 값이 있는 비율은 source 99.2%(빈 것 981) · release 70.9%(빈 것 34,746) · agendaItem 100%(빈 것 3) · type 100% 였다. 당시 컬렉션을 읽기만 해서 잰 값이며, 이후 컬렉션의 집계는 [README](README.md#지금-상태)에 구분했다.

---

## 임베딩

### 설정
| 항목 | 값 |
|------|-----|
| 모델 | BAAI/bge-m3 (이 호스트의 GPU) |
| 차원 | 1024 |
| 입력 한도 | 8,192 토큰. 넘는 청크는 적재 직전에 잘리고, 적재기가 잘린 수를 출력한다 |
| 적재 묶음 | 128 청크 (GPU 미세배치 4) |

> 배치 대기 시간은 임베딩 계산 시간에 대기 비율을 곱한 값입니다. 기본 비율은 CPU 0, CUDA 0.5이며 `SPECTRA_GPU_REST`로 조정합니다. 파일 읽기와 업로드 시간은 별도로 계산합니다.

모델 · 차원 · 한도는 `scripts/common/common/embedding_registry.py` 가 컬렉션별로 정하고, 적재기는 그 값을 읽는다. 외부 임베딩 API 는 쓰지 않으므로 토큰 단가가 없다.

---

## Qdrant 적재

### 실행
```bash
python3 scripts/tsg/RAN/formal/RAN1/phase-6/qdrant/02_load_qdrant.py --recreate
```

### 컬렉션 설정
| 항목 | 값 |
|------|-----|
| 컬렉션명 | ran1_tdoc_chunks |
| 벡터 차원 | 1024 |
| 거리 함수 | Cosine |

### 인덱스 필드
- tdocNumber (keyword)
- meetingId (keyword)
- type (keyword)
- chunkId (keyword)
- sectionTitle (keyword)
- release (keyword)
- agendaItem (keyword)
- source (keyword, 배열)

### 결과
기존 컬렉션 조회의 포인트 집계는 같은 폴더 [README](README.md#지금-상태)에 기록했다. 재실행 후에는 적재 로그와 컬렉션을 조회해 결과를 확인한다.

처음 적재할 때는 원격 임베딩(1536차원)을 썼고, 후속 구축 기록은 로컬 bge-m3로 다시 적재한 컬렉션을 다룬다.

### 옵션

| 옵션 | 동작 |
|---|---|
| `--recreate` | 새 세대로 교체. 벡터 설정이 같으면 upsert 완료 후 이번 실행의 ID 밖 포인트를 정리하고, 설정이 다르면 staging 컬렉션 적재·개수 확인 후 원 이름으로 옮긴다 |
| (없음) | 컬렉션을 두고 전부 upsert |
| `--resume` | 이미 있는 포인트 ID 는 건너뛴다 |
| `--meetings RAN1#124b,...` | 그 회의의 청크만 적재. Phase-10 에서 쓴다 |
| `--tdocs R1-2503343,...` | 해당 TDoc 폴더의 JSON만 읽어 청크를 upsert |

`--recreate` 없이 적재하면 같은 ID의 포인트만 덮어쓴다. 다시 파싱해 한 TDoc의 청크가 줄었으면 없어진 청크의 이전 포인트는 남는다. 재청킹 결과는 아래의 새 시험 컬렉션에서 먼저 비교한다. 전체 교체가 필요하면 보관한 기존 데이터와 전체 입력을 확인한 뒤 `--recreate`를 사용한다.

`--recreate`는 전체 회의를 대상으로 실행한다. `--chunk-type header/body`를 고르면 해당 유형 범위를 교체하며 벡터 설정이 같아야 한다. 같은 설정에서 중간 실패가 나면 이미 성공한 upsert와 나머지 기존 점이 함께 남으므로, 입력을 확인한 뒤 같은 명령으로 다시 실행한다. staging에서 원 이름으로 옮기기 시작한 뒤 실패하면 복구에 쓸 staging 컬렉션을 보존한다.

`--tdocs`는 `--recreate`, `--resume`, `--meetings`, `--chunk-type header/body`와 별도로 실행한다. 벌크 적재는 본문이 있는 청크를 하나 이상 수용해야 성공할 수 있다. 지정 회의가 없으면 종료 코드 2를 반환한다. TDoc 선택 적재에서는 요청 문서나 산출 파일이 없거나, 선택 문서에 본문이 있는 청크가 하나도 없으면 DB 쓰기 전에 실패를 반환한다. 유효한 청크가 기존 소유 회의 선택 규칙에 따라 모두 제외되면 건너뛴 건수로 기록하며 기존 포인트를 보존한다.

### 재청킹 결과를 새 컬렉션에서 비교한다

`--tdocs`는 폴더의 TDoc 번호로 먼저 선택하므로 비대상 JSON은 열지 않는다. 같은 번호가 여러 회의에 있으면 기존 소유 회의 선택 규칙을 적용한다. 요청 문서의 JSON이 손상되었으면 DB 쓰기 전에 실패한다.

[임베딩 등록 안내](../../../../../common/process/internal_embedding_guide.md#3-추가-모델과-컬렉션-등록)에 따라 새 인코더 키와 `ran1_tdoc_trial_chunks`를 등록한 프로필을 먼저 준비한다. 같은 모델로 청킹만 비교할 때에는 현재 모델의 이름·고정 commit·차원·토큰 한도를 새 키에 동일하게 선언한다. 아래 프로필 경로와 TDoc 번호를 실제 준비한 값으로 바꾸고, 시험 컬렉션 이름이 Qdrant에서 사용 중이지 않은지 확인한다. `PY`는 설치한 Python의 절대 경로를 사용한다.

```bash
SPECTRA_EMBEDDING_CONFIG="$PWD/logs/common/embeddings/tdoc-trial-profile.json" \
  "$PY" -B scripts/tsg/RAN/formal/RAN1/phase-6/qdrant/02_load_qdrant.py \
  --collection ran1_tdoc_trial_chunks --tdocs R1-2503343
```

시험 컬렉션의 청크 ID·본문·검색 결과·KG 연결을 대조한다. 한 문서만 넣은 컬렉션은 그 문서의 비교용이다. 검색 경로를 전환하려면 필요한 자료 범위를 모두 적재하고 검증한 뒤 기존 컬렉션과 설정을 보관한 상태에서 변경한다. 이 명령은 기존 컬렉션의 이전 포인트를 삭제하거나 검색 경로를 자동 전환하지 않는다.

---

## Point ID 생성

```python
def generate_point_id(tdoc_number: str, chunk_index: int) -> int:
    id_str = f"{tdoc_number}_{chunk_index}"
    hash_obj = hashlib.md5(id_str.encode())
    return int(hash_obj.hexdigest()[:16], 16)
```

---

## 메타데이터 업데이트

기존 포인트의 메타데이터만 업데이트 (재임베딩 없이):

```bash
python3 scripts/tsg/RAN/formal/RAN1/phase-6/qdrant/03_update_metadata.py
```

source · release · agendaItem · title · type 을 `chunks.json` 의 메타데이터로 다시 쓴다. 메타데이터 붙이기를 다시 돌린 뒤 쓴다.

---

## 스크립트 구조

```
scripts/tsg/RAN/formal/RAN1/phase-6/
├── metadata/
│   └── 01_enrich_metadata.py     # 메타데이터 enrichment
└── qdrant/
    ├── 02_load_qdrant.py         # Qdrant 적재
    └── 03_update_metadata.py     # 메타데이터 업데이트
```

---

## 관련 문서

- [README](README.md)
- [Step-1: Parsing](step1_parsing.md)
- [Step-3: Validation](step3_validation.md)
