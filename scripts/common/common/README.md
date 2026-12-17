# scripts/common/common/ — 공용 모듈 목록

다른 폴더의 스크립트가 `import` 해서 쓰는 공용 모듈을 모아 둔 폴더다. 이 폴더의 파일은
**모두** 아래 표에 적으며, 추가·이동·삭제할 때 목록을 함께 갱신한다.

파일을 남겨 둘지는 `docs/common/standards/record_keeping_standard.md` §1.1 이 정한다.
보존 사유는 실제 재실행 용도로 설명해야 하며, 해당 용도가 없는 파일은 §2 Q4의 정리 기준을 따른다.

## 파일 목록

아래 표는 각 모듈의 역할과 다시 실행할 이유를 기록한다. 사용 코드 수는 코드가 바뀔 때 함께
변하므로 고정 숫자를 두지 않는다. 파일을 정리할 때는 `scripts/`의 전체 Python 파일에서 직접 import와 `common.X` 형태를 함께 확인한다.

| 이름 | 남겨 두는 이유 |
|---|---|
| `__init__.py` | 패키지 표시 파일. 이 파일이 있어서 모듈을 `common.X` 형태로 import 할 수 있다 |
| `answer_maintenance.py` | 이전·신규 원문과 저장 답변 전체를 대조하고 단계 실행 순서를 관리한다. 변경 행·원문 인용·필수 내용·기존 유효 내용의 보존을 검증하며, 파일·DB·모델 호출은 호출자가 제공한다. `evidence_workflow.py`의 maintain 모드가 사용한다 |
| `archive_head.py` | 파일 헤더로 실제 형식(빈 파일·ZIP·7z·RAR·웹 응답·서명 없음)을 구분하는 `sniff`와 수신 실패 사유를 반환하는 `download_failure`를 제공한다. 회의·CR 다운로더와 Phase-0·10 추출기가 같은 판정을 사용한다. RAR 도구가 없으면 `rar_readable`은 `None`이다 |
| `archive_resume.py` | WG별 Phase-10 추출기가 기존 결과와 원본의 전체 해제 트리를 대조해 같은 파일은 재사용하고 누락 파일만 게시한다. 내용·파일 종류·심볼릭 링크 충돌은 실패로 알리며, 중첩 ZIP과 깊이 한도도 같은 절차로 처리한다 |
| `backfill_provenance.py` | TDoc backfill의 원문·Phase-1 목록 근거와 앵커 키·중복 회의 관계를 판정한다. KG 신원 검사와 `prune_stale_backfill.py`가 같은 판정을 공유한다 |
| `axis.py` | **폴더 구조 규칙의 유일한 기준.** `TREE_LAYOUT`(경로를 이루는 부분의 순서) · `FUNCTIONAL_AXES` · `KINDS_BY_PATH` · `FLAT_EXEMPT_BY_PATH` · `tree_path()`. AGENTS.md §5.3 이 이 규칙을 이 파일 한 곳에만 적도록 정한다 |
| `asn1_fragments.py` | 인코더 한도를 넘는 ASN.1 정의를 완전한 바깥 필드 경계로 나누고, 원문 구간·해시·순서·상속 범위를 확인해 전체 정의를 재조립한다. Phase-7 생성 코드와 엔티티·답변·출처 검증기가 공유한다 |
| `chunker.py` | 본문을 실제 인코더 토큰 한도에 맞춰 나누고, 생성된 첨자 역할을 원문 문자 구간과 함께 보존한다. |
| `capability_members.py` | Capability의 이름·셀·본문·판본·해시가 같은 원문 행에 대응하는지 확인하고, 실제 정의에 속한 이름을 반환한다. 검색·feature 계획·답변 검증기가 같은 판정을 사용한다 |
| `script_markup.py` | `<sup>`·`<sub>`의 시작·종료 토큰을 파싱하고, 원문 문자 위치와 첨자의 중첩 관계를 보존하면서 잘린 구간의 태그를 완성한다. |
| `credentials.py` | **비밀값을 읽는 유일한 접근 함수.** 프로세스 환경변수를 먼저 읽고, 값이 없으면 저장소 루트의 `.env`를 확인한다. 파일에 보관하는 비밀값은 그 정본에서 관리한다. 기본값 인자를 받지 않아 값이 없으면 다른 값으로 대신하지 않고 멈춘다. 저장소 루트는 `axis.PROJECT_ROOT` 를 그대로 쓴다 |
| `condition_recovery.py` | 판본별 원문에서 조건·한정·역할·권한을 고정하고 답변의 전달 범위와 제한된 후속 조회를 검증한다. 원문 인용·독립 단계 입력·추가 원문의 Unicode 문자 수 상한을 관리하며, `evidence_workflow.py`의 recover 모드가 소비한다 |
| `docx_reader.py` | 3GPP 배포 `.docx` 의 본문을 읽는 공용 함수. `scripts/tsg/RAN/formal/common` 의 `docx_text.py` · `pool_run.py` 가 부른다 |
| `embedding_registry.py` | 컬렉션별 임베딩 공간 정의(`COLLECTION_ENCODER` — 이 저장소가 만든 컬렉션 목록이기도 하다). 적재 스크립트와 질의 스크립트가 같은 임베딩 공간을 쓰는지를 이 표 하나가 정한다 |
| `document_assets.py` | 검색 payload의 문서 식별자·출처 경로로 기존 표·그림·수식 색인과 로컬 원본을 확인한다. 문서 단위 파일 경로·SHA·JSON 위치를 반환하며, 다운로드·재추출·모델 호출은 수행하지 않는다. |
| `email_vectors.py` | WG별 E-2 적재기가 메시지 청크 payload 구성과 Qdrant 세대·조회·부모별 정리를 공유한다. 각 진입점은 자기 원본 자료·청커·인코더·실행 흐름을 유지하며, 설정과 재시도 함수의 현재 바인딩을 공통 관리기에 전달한다 |
| `qdrant_retry.py` | 정형 자료·이메일 적재기의 전송 오류와 HTTP 408·429·503 재시도를 공유한다. 호출자가 대기 시간의 합계 한도와 시간 함수를 지정하며, 다른 오류는 즉시 전달한다 |
| `test_qdrant_retry.py` | 합성 예외로 상태별 판정·대기 한도·호출 인자와 정형 자료의 WG별 연결 함수가 전달하는 시간 설정을 검사한다 |
| `test_qdrant_generation.py` | 합성 페이지 응답으로 세대 교체·이메일 정리의 반복 커서 거부, 삭제 범위, 종료 페이지 확인과 실패 시 staging 보존을 검사한다. 실제 서비스·모델을 호출하지 않는다 |
| `evidence_workflow.py` | maintain/recover의 단계별 입력과 현재 에이전트의 판단 결과를 검증·재개한다. 명시한 runner로 자동 CLI 실행도 선택할 수 있다. 입력·첫 출력·실패·단계 기록을 해시로 연결하고 저장 응답을 재생해 등록 결과와 답변의 일치를 검증한다. `../bootstrap/run_evidence_workflow.py`가 실행하고 답변·feature 계획의 생성 코드와 검증기가 등록 결과를 확인한다 |
| `ftp_listing.py` | 공식 FTP 목록의 파일·폴더·전체 항목과 원문 검증 기록을 대조한다. 회의 URL 수집기와 bootstrap 다운로더가 원격 신원·로컬 파일명·수집 범위를 같은 규칙으로 대조한다 |
| `gpu_duty.py` | 대량 임베딩 배치 후 계산 시간에 비례해 대기한다. 기본 비율은 CPU 0, CUDA 0.5이며 업무 구축은 `SPECTRA_GPU_REST`로 조정한다. 검색 질의에는 적용하지 않는다. |
| `atomic_io.py` | 텍스트·JSON·복사본을 임시 파일에서 완성한 뒤 교체하거나 새 경로에 게시한다. 기존 권한과 저장소 writer의 공용 inode 잠금을 제공하며, 비공개 상태 파일·검증 기록의 권한은 호출자가 지정한다. `publish_json_set`·`publish_text_set`은 같은 디렉토리의 묶음을 준비해 순차 교체하고 실패 시 이전 파일을 복원한다. 복원 실패 시 복구 사본을 보존한다. 묶음의 순차 가시성·writer 조율·전원 장애 동기화는 호출자의 계약이다. |
| `http_json.py` | 표준 라이브러리만으로 JSON POST를 보낸다. 청크 조회 · 의미검색 · spec 존재 조회 · WG 엔티티 조회의 HTTP 처리를 공유하며, 인코더나 비밀값 설정을 실행하지 않는다 |
| `local_model.py` | 로컬 bge-m3의 저장소·고정 revision·파일 해시를 선언한다. 모델 준비·환경 점검과 실제 tokenizer·encoder가 같은 스냅샷을 사용한다 |
| `qdrant_generation.py` | `--recreate` 세대 교체의 공용 절차. 기존 컬렉션과 벡터 설정이 같으면 새 점을 먼저 올린 뒤 새 세대에 없는 점만 지우고(`prune_outside`, 빈 세대로는 지우지 않는다), 다르면 `__replace_staging` 컬렉션에 적재해 점 수를 확인한 뒤 바꿔 넣는다(`promote_staging`). formal phase-6~9 · TSG_RAN phase-9 · email phase-2/3 적재기가 쓴다 |
| `os_residue.py` | 추출 잔재 파일(AppleDouble `._X` · 워드 소유자 파일 `~$X` · `.DS_Store` 등)의 목록을 한 곳에서 정의하고 지우는 모듈. 잔재 검사와 추출 스크립트가 같은 목록을 쓴다 |
| `rar_archive.py` | 7z 가 풀지 못한 RAR 기고(`.zip` 이름으로 올라온 것)를 libarchive 로 푸는 함수(`extract`)와, 쓰지 않고 같은 판정으로 읽어 보는 함수(`reads`). 회의 · CR 추출기와 phase-10 추출기가 7z 다음에 부르고, `../data-integrity/check_unextracted_inputs.py` 가 같은 판정을 쓴다. 목적지 교체 실패는 기존 폴더로 되돌리며, 복원도 실패하면 원본을 형제 보관 폴더에 남긴다 |
| `resolution_vectors.py` | WG별 Resolution 적재기와 공통 정합화 실행기가 본문 projection·generation 검사·벡터 재사용·변경 전 사본·readback을 공유한다. 정형 원문 정합화도 벡터 유효성 판정을 재사용한다 |
| `review_artifacts.py` | 공용·WG별 검수 경로에서 현재 입력을 선택하고, 보존 기록의 옛 경로를 이관 후 경로로 해석한다. 기록에 남긴 원래 SHA·바이트 수로 파일이 같은지 검증하며, 입력 세대와 재개 조건은 호출자의 계약을 따른다 |
| `tls_policy.py` | 증분 수집기의 TLS 인증서 검증 설정을 확인하고 aria2에 회사 CA 파일을 전달한다. Phase-10·11 수집기가 같은 전송 설정을 사용한다 |
| `tdoc_number.py` | TDoc 폴더 이름에서 TDoc 번호를 얻는 공용 규칙(`tdoc_number_of`). 번호를 만드는 스크립트와 번호가 올바른지 검사하는 스크립트가 같은 규칙을 쓴다 |
| `tdoc_ownership.py` | 같은 TDoc 번호가 여러 회의에 있을 때 정당한 소유 회의를 선언한다. `drop_misplaced()`는 선언된 소유 회의와 다른 청크를 적재 대상에서 제외하고 제외 목록을 반환한다 |
| `approved_cli_process.py` | 프로세스 실행·시간 제한·중단·같은 그룹의 자식 회수를 공유한다. bootstrap 승인 CLI 어댑터·런타임 보고서·통합 무결성 실행기가 소비하며 CLI 인자·모델·권한 정책은 각 호출자가 정한다 |
| `test_approved_cli_process.py` | 합성 로컬 프로세스로 실행 결과·신호 복원·중단 후 자식 회수를 검사한다. CLI 어댑터의 JSON·권한·중첩 회수는 `../bootstrap/test_approved_cli_runner.py`가 검증한다 |
| `test_answer_maintenance.py` | 합성 판본과 결정적 callback으로 변경 행·원문 우선 단계 격리·전체 답변 보존·불확실성·실패 후 fresh QA의 계약을 검사하는 독립 시험 |
| `test_archive_head.py` | 사람이 직접 실행하는 독립 시험. 합성 파일로 빈 파일 · 웹 응답 · 서명 없는 바이트를 받은 것으로 세지 않는지, 분할 표지와 앞에 다른 바이트가 붙은 ZIP · 7z · RAR 서명은 통과시키는지, `.zip` 이 아닌 이름은 아카이브를 약속하지 않는지, RAR 도구가 없을 때 판정하지 않는지 확인한다. 내용 검사(CRC · `7z t`)는 시험하지 않는다 |
| `test_axis.py` | 숫자·확장 단계의 경로 왕복과 단계 값의 경로 이탈 거부를 합성 입력으로 검사한다. |
| `test_asn1_fragments.py` | 합성 원문으로 필드 경계·확장 그룹·정확 재조립·누락/변조 거부와 primary chunk를 공유하는 엔티티·카탈로그 소비를 검사한다 |
| `test_script_markup.py` | 원문 경계·중첩·개행·겹침·긴 첨자의 문자와 역할을 별도로 구현한 문법 검사와 대조한다. |
| `test_chunker_script_markup.py` | 고정 revision의 실제 토크나이저로 행·문자·강제 분할·문단 겹침·토큰 한도에 따른 분할에서 문자와 첨자 역할이 보존되는지 검사한다. |
| `test_chunker_identity.py` | 사람이 직접 실행하는 독립 시험(`main()` + `__main__`). `chunker.py` 를 고칠 때 한 문서의 청크 번호(`chunkIndex`)가 겹치지 않는지 확인한다. 번호가 겹치면 앞의 청크를 덮어써 본문 검색이 누락된다. 고치기 전의 패턴을 넣어 실제로 겹침을 검출하는지도 확인한다 |
| `test_credentials.py` | 사람이 직접 실행하는 독립 시험. 기본값 금지가 함수 시그니처로 유지되는지, `.env` 에 값이 없으면 다른 값으로 대신하지 않고 멈추는지 확인한다. 고치기 전의 패턴을 넣어 실제로 실패하는지도 확인한다 |
| `test_condition_recovery.py` | 합성 원문으로 조건 집합·인용·단계 입력 격리·Unicode 예산·변조와 불확실성 보존을 검사하는 독립 시험. 모델·DB 접속을 사용하지 않는다 |
| `test_docx_reader.py` | 메모리의 합성 DOCX로 인코딩된 본문 경로와 Strict XML 변환을 검사한다. 주석·CDATA·문자열 속 URI 보존도 확인한다. |
| `test_embedding_cardinality.py` | 합성 tokenizer·encoder로 암묵적 모델 프롬프트, 입력보다 짧은 토큰·벡터 결과의 거부와 빈 입력의 모델 로드 생략을 검사한다 |
| `test_evidence_workflow.py` | 임시 디렉토리에서 현재 세션의 단계별 제출·재개와 선택형 CLI 응답을 검사한다. 기록·재생·후보와 답변의 해시 일치·변조 거부·실패 및 timeout 출력 보존을 확인하며 실제 승인 CLI를 호출하지 않는다 |
| `test_http_json.py` | 합성 HTTP 응답으로 요청 형식 · 시간 제한 · 오류 전파와 청크·WG 엔티티 조회의 import 격리를 검사한다. WG 조회 범위 · 오류 판정 · 첫 페이지 건수를 확인하는 오프라인 시험 12개 |
| `test_rar_archive.py` | 사람이 직접 실행하는 독립 시험. zip · 망가진 RAR · 밖으로 나가는 항목 이름을 거절하는지 확인한다. 해독을 가짜로 바꾸고 실제 임시 폴더에서 교체 성공과 이동·복원 실패 시 원본 보존을 검사한다. 정상 RAR 코덱 검증은 별도다 |
| `test_review_artifacts.py` | 임시 파일로 WG 경로 선언, 보존한 검증 기록의 SHA·크기 일치, 경로 이탈·symlink·옛/새 주소 동시 존재·바이트 변경의 거부를 검사한다 |
| `test_zip_names.py` | 사람이 직접 실행하는 독립 시험. 합성 zip 으로 이름 되찾기 · 중앙 목록과 로컬 파일 헤더의 이름 차이 · CRC 오류를 검사한다. 안쪽 ZIP 끝에서 잘린 묶음과 앞에 서로 다른 ZIP 을 이어 붙인 파일을 거절하고, 온전한 ZIP 과 같은 ZIP 을 반복한 파일을 읽는지도 확인한다. `--source` 로 지정한 모듈에도 같은 시험을 적용할 수 있다 |
| `zip_names.py` | ZIP 항목 이름을 원래 문자로 읽는 함수. UTF-8 플래그 없이 UTF-8 이름을 담은 배포 ZIP 을 표준 라이브러리가 CP437 로 풀어 이름이 깨지는 것을 막는다. 항목 이름이 중앙 목록과 로컬 파일 헤더에서 다른 zip 도 내용을 CRC 확인과 함께 푼다(`members()` · `testzip()`) |
| `chunk_projection.py` | 문서 세대 전체의 본문·소유 문서·chunkId·point ID를 검사하고, 누락·중복·충돌이 있으면 전체 세대를 거절한다. 적재 전 신원·본문 검사가 같은 판정을 사용한다. |
| `company_scope.py` | 최초 구축과 회의 증분 처리의 회사 포함 기준을 공유한다. 저장된 scope의 정수 조건을 검사하고, 범위 기록이 없을 때의 기본값도 한곳에서 정한다. |
| `email_fetch_status.py` | 저장 메일의 fetch 상태를 알려진 분류로 해석한다. 손상·미상 상태를 재시도 대상으로 구별하며 수집기와 검증기가 공유한다. |
| `email_message_index.py` | ETSI 메시지 목록 HTML과 WG 신원·archive 날짜·중복을 검사한다. 저장 index와 수집 완료 기록을 대조하며 HTTP 요청과 파일 쓰기는 호출자가 수행한다. |
| `markdown_structure.py` | 마크다운 코드 울타리와 그 내부 줄을 구분하는 순수 파서다. 코드 예시를 산문 판정에서 구별하는 호출부가 공유한다. |
| `operation_targets.py` | 자동 갱신의 사전 조회와 실제 하위 적재기가 같은 Neo4j·Qdrant 대상을 사용하는지 확인한다. 자격증명 값은 진단문에 기록하지 않는다. |
| `payload_text.py` | payload의 우선순위 필드에서 비어 있지 않은 문자열 본문을 고른다. 구조 객체·숫자를 본문으로 바꾸지 않고 문자와 개행은 보존한다. |
| `test_atomic_io.py` | 합성 임시 파일로 교체·게시·복사·권한·실패 정리·writer 경합과 잠금 inode 계약을 검사한다. |
| `test_chunk_projection.py` | 합성 문서 세대로 빈·잘못된 본문, 소유 신원, chunk·point ID 충돌의 거절과 정상 세대 보존을 검사한다. |
| `test_email_fetch_status.py` | 합성 메일의 손상·미상 상태 분류와 기존 검증기의 실패 종료·재검증 결과를 임시 디렉토리에서 검사한다. |
| `test_ooxml_relationship_parts.py` | 메모리 ZIP으로 DOCX package 관계의 실제 본문·상대 경로·URI 해석과 외부·누락·이탈 경로의 거절을 검사한다. |
| `collection_sources.py` | 선택한 회의 파일·규격 아카이브의 경로·크기·SHA-256을 검증하고, 정해진 다운로드 상한 내에서 받은 파일을 원자적으로 교체한다. |
| `metadata_filter_scope.py` | 실제 payload 표본과 WG별 검사 항목으로 메타데이터 필터의 양성·음성 사례를 구성한다. |
| `phase1_identity.py` | 원본 목록 파서에서 TDoc 식별자만 읽는다. 회사명 정규화와 산출물 생성은 후속 단계가 담당한다. |
| `rdf_terms.py` | RDF의 일반 문자열과 `xsd:string`을 같은 형식으로 정규화해 SHACL 값 비교에 사용한다. 언어 태그와 다른 자료형은 보존한다. |
| `search_evidence.py` | 검색 후보에서 다른 절만 가리키는 문장을 식별하고 본문 근거를 선택한다. 원문·점수·식별자와 유효한 짧은 정의를 보존한다. |
| `section_spec_number.py` | Section의 소속 Spec에서 `specNumber`를 정하는 규칙을 공유한다. 적재·감사·누락값 보완이 같은 판정과 Cypher를 사용한다. |
| `service_endpoints.py` | 공용 Qdrant 주소와 WG별 Neo4j 주소를 제공한다. Neo4j 환경변수의 포트가 선택 WG와 다르면 접속 전에 거절한다. |
| `test_embedding_consumers.py` | 보조 컬렉션 이름이 등록 인코더와 연결되는지 합성 입력으로 검사한다. 원문 추출·DB·모델 호출은 대체한다. |
| `test_document_assets.py` | 임시 파일로 문서별 표·그림·수식 위치, 접미사 TDoc, 파일 해시와 안전한 경로·크기 제한을 검사한다. |
| `test_search_evidence.py` | 상호참조 문장과 짧은 정의의 구별, 후보 수 제한, 검색 호출부의 선택 규칙을 합성 입력으로 검사한다. |
| `test_service_endpoints.py` | 기본·사용자 지정 Neo4j 주소와 WG별 포트 검사를 확인하고, 다른 WG 환경변수와 잘못된 주소를 거절하는지 검사한다. |
| `update_finalization.py` | TS·TR 갱신의 CQ 사후 검증, 완료 기록, 보고서 저장과 실행 이력 정리를 공유한다. |
| `update_runtime.py` | 같은 저장소·WG의 갱신 실행을 잠그고, 읽은 뒤 다른 실행이 바꾼 상태 파일을 덮어쓰지 않도록 검사한다. |

## 검사 실행 범위

`test_chunker_identity.py`는 캐시에 있는 로컬 bge-m3 토크나이저가 필요하다.
실행 환경의 패키지 판본은 `scripts/common/bootstrap/requirements.txt`에 있다.
루트의 `uv.lock`만 설치한 환경에는 `transformers`가 포함되지 않으므로 이 시험이
실패할 수 있다. 토크나이저가 없는 실행을 토큰 한도 검증 통과로 기록하지 않는다.

`../data-integrity/run_all_integrity_checks.py --release`는 이 디렉터리의
`test_*.py`를 `common_units`에 등록한다. `test_archive_head.py` ·
`test_rar_archive.py` · `test_zip_names.py`는 `main()`에서 판정하므로 별도 명령으로 실행한다.
`test_chunker_script_markup.py`에서는 모델 없이 실행할 수 있는 지정된 7개 검사만 등록한다.

`test_chunker_identity.py` · `test_credentials.py`와
`../llm_quality/validate_cache_sync.py`는 이 배포 검사 목록에 포함하지 않는다.
필요한 로컬 입력과 실행 환경을 준비해 직접 실행한다. 수동 실행 결과를 기록할 때는
사용한 Python 환경과 종료 코드를 함께 남기고, 그 결과를 전체 통합 검사 통과로
해석하지 않는다.

`test_answer_maintenance.py` · `test_condition_recovery.py` · `test_evidence_workflow.py`는
`common_units`에 등록된 합성 검사다. 같은 Python 환경에서 각 파일을 `python -B`로
직접 실행할 수도 있다. 합성 입력과 저장 응답의 구조·해시 연결 조건을 확인한다. 실제 원문 수집과
모델의 의미 판단은 해당 workflow의 실행 기록과 검토 결과에서 확인한다.

`test_http_json.py`도 `common_units`에 등록되며 표준 라이브러리와 합성 응답만 사용한다.
`python3 scripts/common/common/test_http_json.py`로 직접 실행할 수도 있다. 이 결과는 실제
Qdrant 접속 · 코퍼스 내용 · 임베딩 모델의 동작 검증을 포함하지 않는다.

## 여기 두지 않는 것

- 경로를 **손으로 이어 붙인 문자열**은 여기 두지 않는다. 경로는 `axis.tree_path()` 로
  만들고, 그 규칙은 `../data-integrity/check_tsg_axis_adoption.py` 와
  `../data-integrity/check_axis_grammar.py` 가 검사한다.
