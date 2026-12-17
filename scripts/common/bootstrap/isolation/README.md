# 새 Ubuntu에서 사내 설치 사전 시험

`../isolated_smoke.py`는 현재 작업 환경과 분리된 Docker daemon과 Ubuntu 22.04 실행기를 만든다. 기본 실행은 계획만 출력한다.

```bash
python3 -B scripts/common/bootstrap/isolated_smoke.py
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step prepare
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step install-python
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step status
```

별도 시험은 `--prefix spectra-other-run`과 다른 `--receipt logs/common/bootstrap/.../receipt.json`을 함께 지정한다. 최초 준비는 같은 이름의 volume이 있으면 중단한다. 이미 준비한 환경은 `status`로 확인한다. 준비 중 내려받기에 실패한 경우 검증 기록(receipt)과 단계 로그를 먼저 확인한다. `finish-prepare`는 초기 격리 검증 결과가 기록되어 있고 daemon·repo가 여전히 빈 상태일 때만 준비를 이어 간다.

바깥 컨테이너는 중첩 Docker 실행에 필요한 privileged 모드와 새 named volume 두 개만 사용한다. 호스트 경로·호스트 Docker socket·호스트 network 모드·호스트 포트 연결을 받지 않는다. 처음 `network=none` 상태에서 빈 daemon과 별도 network namespace를 확인한다. 그 빈 컨테이너만 다시 만들어 `bridge`로 전환하고 인터넷 다운로드를 진행한다. 두 named volume은 계속 유지된다.

안쪽 Ubuntu 실행기는 바깥 DIND가 제공하는 `/work`와 **새 DIND socket**만 받는다. 안쪽 `network=host`는 DIND의 network namespace를 사용하므로 내부 서비스의 `localhost`를 가리킨다. 호스트의 기존 Neo4j·Qdrant 주소와 socket을 전달하지 않는다.

안쪽 daemon의 기본 bridge는 `10.253.0.1/24`, 추가 network의 address pool은 `10.252.0.0/16`에서 `/24` 단위로 지정한다. 바깥 Docker bridge와 안쪽 기본 bridge가 모두 `172.17.0.0/16`을 쓰면 인터넷 다운로드와 내부 서비스 연결이 끊어질 수 있어 서로 다른 대역을 사용한다. 조직의 경로가 이 시험 대역을 이미 사용하면 새 시험 환경을 만들기 전에 대역 설정을 조정한다.

Compose가 해석하는 bind 원본도 같은 새 volume을 가리키도록 DIND 내부에 `/workspace → /work` 별칭을 만든다. 실행기에서 사용하는 `/workspace/...` 절대경로가 daemon에서도 같은 파일로 해석되는지 실제 bind probe의 파일 해시로 확인한다.

[Ubuntu 빌드 파일](ubuntu2204.Dockerfile.txt)은 빈 빌드 컨텍스트에서 Python 3.10, LibreOffice와 `python3-uno`, libarchive, 개발 헤더, Docker CLI와 Compose를 설치한다. `install-python`은 `PYTHON_SOURCE_PATHS`에 선언한 `requirements.txt`와 설치용 소스만 새 볼륨에 복사하고 각 파일의 SHA-256을 확인한다. 원본 `.env`와 가상환경, 모델 캐시, 원문과 DB는 원래 환경에 둔다. 별도 가상환경에서 고정 pip를 설치하고 패키지 설치와 검증에 모두 `--profile cpu`를 사용한다. CPU 전용 PyTorch 휠은 CPython 3.10과 Linux x86_64용이다.

`SPECTRA_PYTHON_DOWNLOAD_MODE`가 기본값 `auto` 또는 `bounded`이면 공식 CPU 휠을 먼저 검증해 캐시에 저장하고 의존성을 확인한 뒤 나머지 휠을 검증해 설치한다. `pip`를 선택해도 PyTorch는 고정된 공식 CPU 휠을 사용한다. 설치 후 `pip check` 결과와 패키지 목록은 `/workspace/python-package-inventory.json`에 기록한다.

조직 네트워크가 별도 CA를 사용하는 새 시험은 `prepare --ca-cert`로 시작한다. 공개 PEM의 형식·만료·1 MiB 크기 제한을 Docker 작업 전에 검사하고, CA 내용 해시와 설치 순서를 검증 기록에 저장한다. 공개 인증서만 해당 기록 폴더에 보존하며 개인키와 인증서 외의 내용은 거절한다.

```bash
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step prepare --ca-cert /approved/public-ca.crt
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step install-python
```

초기 `network=none`의 빈 daemon 증명 뒤, online DIND는 `docker create`로 만든다. 공개 CA와 내용 해시 검사 진입점을 `docker cp`로 전달하고, 시스템·Docker Hub registry trust 등록을 마친 다음 `dockerd`를 시작한다. Ubuntu 실행기에도 같은 인증서 바이트를 설치한다. TLS 검증은 계속 사용한다. 별도 빈 daemon의 실제 시험에서 이 순서로 고정된 Neo4j·Qdrant 두 이미지의 직접 다운로드와 RepoDigest 일치를 확인했다.

`finish-prepare`는 기록된 공개 CA를 다시 검증하여 같은 설치 순서를 사용한다. `--ca-cert`를 다시 지정하면 기존 SHA와 일치해야 한다. 준비 도중 인증서·설치 순서 변경, staged 인증서 손상·symlink, CA가 없던 준비에 CA를 추가하는 재개는 거절한다. 인증서를 바꿀 때는 새 prefix와 검증 기록 경로로 시험을 시작한다.

CA 설치 뒤 helper가 실행하는 pip·requests·SSL 호출은 새 컨테이너의 `/etc/ssl/certs/ca-certificates.crt`를 사용한다. 실행기를 직접 조작하는 명령에서도 `PIP_CERT`, `REQUESTS_CA_BUNDLE`, `SSL_CERT_FILE`을 이 컨테이너 경로로 지정한다. 원래 컴퓨터의 인증서 경로나 환경 파일을 전달하지 않는다.

기존 실행기에는 `--step trust-ca --ca-cert /approved/public-ca.crt`로 공개 CA를 등록할 수 있다. 이미 시작한 daemon이 이전 trust를 유지하는 경우가 있어 이 작업은 직접 image 다운로드 성공과 구분한다. 실행 중인 daemon·서비스는 이 명령으로 재시작하지 않는다. 이미지 content ID를 대조한 archive 반입, 시작 전 CA 등록 후 직접 다운로드는 각 실행의 검증 기록으로 구분한다.

helper는 pip 26.2.2를 먼저 고정 설치하고 `PIP_DEFAULT_TIMEOUT=120`, `PIP_RESUME_RETRIES=10`으로 큰 휠의 중단 후 재개를 사용한다. fresh Ubuntu 기본 pip 22.0.2가 대용량 전송 중 중단된 측정과 이어지는 설치 결과를 각각 로그로 보존한다. HF cache도 새 volume의 `/workspace/hf-home`으로 지정한다.

휠 전송이 중단되면 **`install-python`이 준비한 시험 실행기 안에서** 같은 CPU 프로필과 캐시로 재시도한다. `SPECTRA_BOOTSTRAP_TOOLS`에는 호스트 검증 기록의 `python_bootstrap_source.runner_root` 값을 지정한다. 이 명령은 해당 디렉터리에서 검증한 설치 소스와 `requirements.txt`를 사용한다.

```bash
PY=/workspace/preflight-venv/bin/python
: "${SPECTRA_BOOTSTRAP_TOOLS:?검증 기록의 python_bootstrap_source.runner_root를 지정한다}"
tools="$SPECTRA_BOOTSTRAP_TOOLS/scripts/common/bootstrap"
"$PY" -B "$tools/install_python_packages.py" --profile cpu --mode bounded --execute \
  --cache-root /workspace/python-downloads &&
"$PY" -B "$tools/collect_python_inventory.py" --profile cpu \
  --output /workspace/python-package-inventory.json
```

모델도 고정 revision의 파일 목록과 내용 해시를 유지하면서 bounded HTTPS 전송을 선택할 수 있다. 다음 명령은 **별도로 프로젝트 소스 번들을 시험 실행기에 복사한 뒤 해당 저장소 루트에서** 실행한다. `download_pinned_model.py`는 초기 설치용 소스 복사 목록에 포함되지 않는다. 기존 branch ref를 보존하고 고정 commit snapshot과 상대 blob link를 만든다. 동일 cache의 downloader들은 Hugging Face와 같은 per-blob lock을 사용한다. 중단 후 재실행하면 완료한 조각의 실제 바이트 해시를 다시 대조한다.

```bash
python -B scripts/common/bootstrap/download_pinned_model.py --execute --transport http-range --connections 8 --cache-dir /workspace/hf-home/hub --receipt /workspace/model-download-receipt.json
```

`--transport auto`는 aria2가 있으면 먼저 사용하고 전송 실패 시 별도 journal의 bounded HTTPS로 이어 간다. aria2가 없어도 bounded HTTPS를 사용한다. 명시한 `aria2`·`http-range`·`huggingface` 프로필은 해당 전송 방식으로 실행한다. 이미 고정 hash와 일치하는 전체 snapshot은 망에 접속하지 않고 재검증하여 사용한다. TLS 검증은 모든 방식에서 유지한다. dependency inventory에는 설치 이름·버전·license expression·license classifier·license 파일명만 기록하며 author/email과 사용자 경로를 넣지 않는다.

프로젝트 source bundle 복사, 실제 문서 수집·모델 다운로드·그래프 구축·답변 인수 시험은 이 초기 준비 이후의 별도 실행이다. 각 단계는 실제 실행 로그와 입력 해시로 판정한다. 초기 프로필은 CPU 시험이며 GPU 전달과 CUDA 실행은 별도 실측으로 확인한다.

검증 기록의 기본 경로는 `logs/common/bootstrap/deployment-prep/isolation/receipt.json`이며, 단계별 로그도 같은 폴더에 기록한다. 새 volume을 자동 삭제하지 않으므로 시험 중단 뒤에도 설치 상태와 증거가 유지된다. 이 도구는 외부 배포나 업로드를 실행하지 않는다.
