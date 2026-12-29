# 사내 설치 안내

[English](../../en/common/process/internal_install_guide.md) · **한국어**

자신의 실행 환경에서 공식 3GPP·ETSI 원문을 내려받아 **온톨로지·지식 그래프·벡터 DB를 구축하는
순서**를 안내합니다. 구축한 자료로 승인 에이전트와 질문·기능 기획·보고서 작업을 수행합니다.
프로젝트 관리자와 삼성전자의 지원은 [프로젝트 소개](internal_project_overview.md#project-acknowledgments)에 나와 있습니다.

먼저 [개인 PC/서버 분기](internal_agent_workflow.md#installation-target)에서 실행 환경과 공유 여부를
정합니다. Windows·WSL2 환경은 2.1절부터, Linux Ubuntu 직접 설치는 2.2절의 Ubuntu 도구·Engine
준비부터 확인합니다. 공유 서버는 운영자가 OS·Python·Docker와 소스·데이터·DB·포트·저장소·권한의
독립 환경을 먼저 할당합니다. 기존 서비스의 재기동은 운영자가 영향 범위를 확인한 경우에 수행합니다.
설치기의 [실행 위치와 자원 설정](#installation-target)은 수집할 자료와 별도로 정합니다.

처음에는 **대표 자료로 구축·검색·갱신 흐름을 확인**합니다. 이미 소량 검증을 통과했다면
[첫 질문 한 건](internal_user_manual.md#first-question)을 현재 Claude Code 또는 Codex 대화에 보내세요.
에이전트가 기존 자료를 확인하고, 필요한 자료가 더 있을 때만 별도 빈 DB에 업무용으로 구축합니다.

| 현재 할 일 | 진행할 절 |
|---|---|
| Windows·WSL2·Docker와 다운로드 환경 준비 | 1~4절 |
| 작은 입력으로 설치·KG·벡터 검색 연결 확인 | 5.1절 |
| 첫 질문에 필요한 규격·Release 또는 회의 자료 선택 | 5.2절 |
| 원문을 검토해 개인 입력 준비 | 5.3절. 해당 생성·적재 단계 전에 준비 |
| E5(메일 질의 문맥·검수 단계)를 포함한 최초 구축 | 6절의 설치 준비 → 5.3절의 수집·검토 입력 → 7절의 실제 구축 순서 |
| 업무 범위의 설치 준비 → 구축 → 완료 확인 | 6절 → 7절 → 9절 |
| 실패 원인 확인과 재개 | 8절·10절 |

이 문서는 설치·최초 구축 명령의 **기준 문서(정본)**입니다. 에이전트와 목적·범위를 정할 때는
[시작 안내](internal_agent_workflow.md)를 읽고, 선택한 실행 경로의
[완료 확인 조건](internal_deployment_readiness.md#최신-작업-소스의-최종-인수-조건)을 대조하세요.
구축 후에는 [사용자 매뉴얼](internal_user_manual.md)로 이어갑니다. 실행기를 수정하거나
재개 조건을 조사할 때는 [bootstrap README](../../../scripts/common/bootstrap/README.md)를 참조하세요.

최초 구축과 소량 검증의 기본 로컬 임베딩 모델은 `BAAI/bge-m3`입니다. 다른 로컬 모델의
비교·전환은 구축 후 [임베딩 안내](internal_embedding_guide.md)를 따릅니다.

## 1. 설치 전에 이해할 것

전달받는 것은 코드·스키마·수동 설정·수집 목록·스킬입니다. 각 PC에서 원문을 직접 받고,
본문을 파싱한 뒤 그래프와 검색용 벡터를 생성합니다. 처음 실행할 때는 자료·패키지·모델을
내려받는 시간과 파싱·임베딩 시간이 필요합니다.

| 이 안내의 용어 | 의미 |
|---|---|
| 온톨로지·KG | 온톨로지는 항목의 종류·속성·관계를 정의한 설계이며, KG(지식 그래프)는 실제 항목과 관계를 Neo4j에 저장한 결과입니다 |
| 모델 가중치 | 미리 학습된 모델의 수치 매개변수를 담은 파일입니다. 기본 임베딩 모델은 `BAAI/bge-m3`이며, 각 PC에서 내려받아 사용합니다 |
| 임베딩·VDB | 임베딩은 본문·질의를 검색용 벡터로 바꾸는 작업이며, VDB(벡터 DB)는 그 벡터와 본문을 Qdrant에 저장합니다 |
| WG·자료 | WG는 워킹그룹이며, 자료는 회의 자료·TS(기술 규격)·CR(변경 요청)·TR(기술 보고서)·이메일을 뜻합니다 |
| CQ·gate | CQ는 구축한 지식이 답해야 할 검증 질문이며, gate는 다음 단계로 진행하기 전에 수행하는 검사입니다 |
| CLI·승인 에이전트 | CLI는 터미널에서 실행하는 프로그램입니다. 승인 에이전트는 회사에서 허용한 Claude Code·Codex 등의 도구이며, 승인 CLI는 이를 명령으로 호출하는 연결 경로를 뜻합니다 |
| 메일 E0~E5 | 이메일 처리 단계입니다. E0 수집·정규화, E1 메일 KG, E2 메일 VDB, E3 문서 연결, E4 연결 상태·지표, E5 질의 문맥 제공·검수로 이어집니다 |

모델 파일을 준비한 뒤, 자신의 PC에서 받은 원문을 파싱하고 검색용 벡터와 DB를 새로 만듭니다.
기본 구축은 미리 학습된 모델을 그대로 사용해 벡터를 생성하는 과정입니다. 자신의 문서로
모델을 새로 학습하는 작업과 구분하세요.

같은 코드라도 선택한 WG·회의·원문 판본에 따라 결과가 달라집니다. 선택 목록, 다운로드
기록, 모델 revision(고정 판본), CQ 결과를 함께 보존하면 자신의 구축 범위를 확인할 수 있습니다.
파일의 SHA-256은 내용이 같은지 대조할 때 쓰는 해시값입니다.

설치 환경과 소량 구축의 점검 순서는
[배포 점검 안내](internal_deployment_readiness.md#새-가상환경의-설치통합-검증)를 따릅니다.
패키지·모델의 판본과 실제 검색 결과는 자신의 실행 기록으로 확인합니다.
2.3절에는 패키지와 모델의 실측 용량이 있습니다. 자료 처리 시간과 메모리·디스크 사용량은
선택한 범위에서 측정합니다.

### 새 DB 환경을 준비한다

여러 적재기와 검사기는 `localhost`와 고정 포트·컨테이너·볼륨 이름을 사용합니다.
설치는 **새 빈 PC**, 또는 `localhost`와 Docker daemon(컨테이너 관리 서버)이 모두 새 DB에 연결되는 **독립 환경**에서
실행합니다. Desktop·Engine 중 선택한 제품보다 **실제로 연결한 daemon과 네트워크**를 기준으로 확인합니다.
다음 조회는 2.2절의 Docker 연결·권한 준비를 마친 뒤 실행합니다.

```bash
docker info --format 'daemon={{.ID}} root={{.DockerRootDir}}'
docker ps -a
docker volume ls
```

같은 daemon ID는 같은 컨테이너·볼륨 환경을 뜻합니다. 다른 ID라도 호스트의 `localhost` 포트가
공유될 수 있으므로, 독립 환경에서는 기존 daemon과의 구분에 더해 DB 포트와 고정 이름의
컨테이너·볼륨이 비어 있는지 확인합니다. 소량 검증은 RAN1 Neo4j의 7474·7687과 Qdrant의
6333·6334를 사용하며, 실제 빈 환경 검사는 실행기가 수행합니다. 코드 폴더나 WSL 배포판을
나누는 것만으로 이 조건이 충족되지는 않습니다. 특히 Desktop의 WSL Integration은 여러
배포판이 같은 daemon을 사용할 수 있습니다. 실행 도중 context·`DOCKER_HOST`·연결 daemon을
바꾸면 저장된 daemon ID와 달라지므로, 같은 검증 작업을 그대로 이어갈 수 없습니다.

기존 데이터가 있는 환경은 최초 실행 시 거절합니다. 기존 컨테이너나 볼륨을 지워 이 검사를
통과시키지 말고, 새 PC 또는 별도 Docker daemon·네트워크를 가진 환경을 준비합니다.
같은 PC의 다른 범위 구축과 복구도 이 조건을 적용합니다.

## 2. Windows와 Ubuntu 준비

### 2.1 PowerShell에서 WSL2를 준비한다

관리자 PowerShell에서 사용 가능한 배포판을 확인하고 Ubuntu 22.04를 설치합니다.
기존 설치가 있으면 먼저 목록만 확인합니다. Windows 업데이트·재부팅과 Linux 계정 생성이
필요할 수 있습니다. 현재 요건과 명령의 기준은 [Microsoft WSL 설치 안내](https://learn.microsoft.com/en-us/windows/wsl/install)입니다.

```powershell
wsl --list --online
wsl --install -d Ubuntu-22.04
wsl --list --verbose
wsl --version
```

`wsl --list --verbose` 출력에서 사용할 Ubuntu의 `VERSION`이 `2`인지 확인합니다. 이후 명령은 별도 표시가
있는 PowerShell 블록을 제외하면 **Ubuntu 터미널의 Bash 명령**입니다.

<a id="22-docker-desktop을-연결한다"></a>

### 2.2 Docker를 연결한다

Linux Ubuntu 서버는 아래 공통 도구와 Engine 부분을 확인하고 Desktop·WSL 전용 설정을
건너뜁니다. 운영 중인 공유 Engine은 운영자에게 연결·권한 준비를 요청하고, 아래 재기동 명령을
그대로 적용하지 않습니다. 환경별 진입과 역할은 [시작 안내](internal_agent_workflow.md#installation-target)를 따릅니다.

이 절에서는 공통 도구를 준비하고 Docker 연결을 확인합니다. **Windows·WSL2에서는 Desktop과
WSL2 Engine 중 한 경로를 선택**하고, Linux Ubuntu 서버에서는 운영자가 준비한 Engine에 대한 현재 세션의 접근을
확인합니다. **CA는 인증기관(Certificate Authority)**을 뜻합니다. 회사가 HTTPS 연결을 중계하는
환경에서는 담당자가 제공한 CA 인증서를 신뢰 저장소에 등록해야 합니다. 회사 프록시·CA가
필요하면 4.1절의 셸 프록시와 4.2절의 Ubuntu CA부터 준비합니다.
Engine daemon의 설정·기동은 아래 패키지 설치 후에 진행합니다.

#### 실행 권한과 공통 도구

**사용자와 에이전트의 역할:** `sudo`가 필요한 OS 패키지·회사 CA 설치, 그룹 변경과 daemon
기동은 사용자가 자신의 터미널에서 직접 실행합니다. Claude Code·Codex는 필요한 명령과
확인 항목을 제시하고 결과를 확인합니다. 일반 사용자 권한의 조회·설정·검증은 에이전트가 수행합니다.
비밀번호는 사용자 터미널에서만 입력합니다.
이후 설치·구축 스크립트는 같은 일반 사용자 계정으로 실행합니다. Neo4j가 그 사용자의
UID/GID로 파싱 산출물을 읽으므로, 설치기 전체를 `sudo`로 실행하는 방식으로 대체하지 않습니다.

먼저 공통 OS 도구를 준비합니다. 회사 인증서가 필요한 망에서 `apt-get`부터 실패하면
[4절](#4-네트워크ca승인-cli-준비)과 사내 담당자의 절차로 시스템 CA·프록시를 먼저 준비합니다.
`cat /etc/os-release`와 `uname -m`으로 OS·아키텍처를 확인합니다. 아래 패키지 명령은
Ubuntu 22.04 기준입니다. 기존 Ubuntu 20.04에서는 Python 3.10이나
Compose V2의 패키지 제공 여부가 다를 수 있으므로 사내에서 승인한 설치 절차를 확인하세요.
별도로 준비한 Python 3.10은 `PYTHON`으로 선택하고, OS·LibreOffice가 사용하는
`/usr/bin/python3`는 그대로 유지합니다.

```bash
sudo apt-get update &&
sudo apt-get install -y git curl python3.10-venv python3.10-dev build-essential pkg-config \
  libxml2-dev libxslt1-dev aria2 p7zip-full libreoffice-writer python3-uno pandoc libarchive13 ca-certificates &&
python3.10 --version &&
/usr/bin/python3 -c 'import uno; from com.sun.star.beans import PropertyValue; print("LibreOffice UNO ready")'
```

기대 결과는 `Python 3.10.x`와 `LibreOffice UNO ready`입니다. Word 변환물 복구는 시스템
`/usr/bin/python3`와 LibreOffice의 `python3-uno`를 사용합니다. `uno`·`com`을 pip로 설치하는
방식과 구분합니다.

#### 현재 설치를 확인하고 경로 선택

Windows·WSL2에서는 회사에서 허용하는 다음 **두 경로 중 하나**를 선택합니다. Linux Ubuntu에서는
경로 B의 Engine 준비와 공통 완료 확인을 적용하며 Windows 설치 폴더 조회는 건너뜁니다.
현재 환경을 살펴볼 때는 아래를 사용합니다. Windows 설치 폴더의 존재는 참고 정보이며,
실제 연결 대상은 context와 daemon 조회 결과로 확인합니다. `DOCKER_CONTEXT`가 있으면 해당
context가, 그 외 `DOCKER_HOST`가 있으면 해당 주소가 기본 context보다 우선합니다.
환경변수 값과 아래 연결 주소를 로컬에서 대조하고, 대상 확인 전에는 context·환경변수를 바꾸지 않습니다
([Docker context 안내](https://docs.docker.com/engine/manage-resources/contexts/)).

```bash
ls -ld '/mnt/c/Program Files/Docker' 2>/dev/null || true
cat /proc/1/comm
command -v docker || true
if command -v docker >/dev/null 2>&1; then
  docker context show
  docker context ls
  docker info --format 'daemon={{.ID}} root={{.DockerRootDir}}'
fi
```

Docker가 이미 동작한다면 그 설치 경로와 데이터·설정을 유지합니다. Windows·WSL2에서는 Desktop
통합과 WSL 내부 Engine 중 **하나를 이 설치의 Docker 연결 경로로 선택**합니다. 같은 Ubuntu에서 두 경로를
동시에 기동하지 않고, 기존 데이터와 설정을 확인한 뒤 사용할 daemon을 정합니다.

<a id="docker-desktop"></a>

#### 경로 A: Docker Desktop의 WSL Integration

회사에서 허용하는 Docker Desktop을 설치·시작하고 WSL2 backend를 선택합니다.
`Settings > Resources > WSL Integration`에서 사용하는 Ubuntu를 켭니다.
이 경로에서는 Ubuntu에 별도 Engine을 설치하는 경로 B를 생략하고 아래 **공통 완료 확인**으로
이동합니다. `wsl --version`의 구성요소 판본을 [Docker의 WSL2 요건](https://docs.docker.com/desktop/features/wsl/)과
대조합니다. 최소 WSL 2.1.5가 필요하며, 갱신이 필요하면 PowerShell에서 `wsl --update`를
실행합니다. 배포판 목록의 `VERSION 2`와 WSL 구성요소 판본은 서로 다른 항목입니다.

<a id="docker-engine-wsl"></a>

#### 경로 B: WSL2 Ubuntu에 Docker Engine 설치

Desktop을 사용하지 않는 WSL2와 Linux Ubuntu 직접 설치는 Engine과 Compose V2를 준비합니다.
공유 서버에서는 운영자가 준비한 연결을 확인하고, 아래 신규 설치 명령은 운영자와 필요성을 확인한 경우에 적용합니다.
아래는 Ubuntu 22.04 기준이며, [Compose V2 패키지](https://packages.ubuntu.com/jammy-updates/docker-compose-v2)는
`jammy-updates`의 `universe`에 있습니다. 사내 Ubuntu 미러를 사용한다면 이 저장소와 패키지의
제공 여부를 확인합니다. 이미 Docker 공식 저장소의 `docker-ce` 계열을 사용 중이라면 해당
설치를 유지합니다. Compose가 없으면 같은 공식 저장소의 `docker-compose-plugin`을 준비하며
([Compose 설치 안내](https://docs.docker.com/compose/install/linux/)), 아래 Ubuntu 패키지와 섞어 설치하지 않습니다.
패키지 계열을 전환할 때는 [Docker의 충돌 패키지
안내](https://docs.docker.com/engine/install/ubuntu/#uninstall-old-versions)에 따라 기존 데이터와 설정을 먼저 검토합니다.

```bash
sudo apt-get update &&
apt-cache policy docker.io docker-compose-v2
```

두 패키지 모두 설치 후보가 있을 때 다음을 실행합니다. 후보가 없으면 사내 미러의
`jammy-updates`·`universe` 제공 여부를 담당자와 확인합니다.

```bash
sudo apt-get install -y docker.io docker-compose-v2
```

설치 성공 뒤에 일반 사용자 접근을 준비합니다.

```bash
sudo groupadd -f docker && sudo usermod -aG docker "$(id -un)"
```

이 경로는 `get.docker.com`이나 `download.docker.com` 접속을 요구하지
않습니다. `docker` 그룹은 daemon을 관리할 권한을 부여하므로 회사의 허용 정책에 따라
등록합니다([Docker의 일반 사용자 설정](https://docs.docker.com/engine/install/linux-postinstall/)).

<a id="docker-group-session"></a>

#### Docker 보조 그룹을 새 세션에 반영

**그룹 변경을 현재 실행 세션에 반영합니다.** `usermod`는 계정 설정을 바꾸며 이미 실행 중인
터미널·Claude Code·VS Code에는 변경 전 그룹 목록이 남아 새 그룹이 자동으로 반영되지 않습니다.
새 Ubuntu 터미널에서 아래를 확인합니다. 그룹이 반영됐다면 그 터미널에서 에이전트를 새로 시작합니다.

```bash
id -u
id -g
id -g "$(id -un)"
id -G
id -nG
```

현재 `id -g`와 계정 기본 그룹인 `id -g "$(id -un)"`가 같고, `id -nG`에 `docker`가 있어야 합니다.
`id -G`는 현재 세션의 숫자 그룹 목록입니다. 에이전트가 설치기를 실행할 세션에서도 같은 조건을
확인합니다. 새 터미널에도 그룹이 반영되지 않으면 에이전트와 Ubuntu 세션을 닫고 다시 로그인합니다.
그래도 WSL 배포판 종료가 필요할 때는 실행 중인 작업의 영향을 먼저 확인하고, PowerShell에서
`wsl --list --verbose`로 이름을 확인해 해당 배포판만 `wsl --terminate Ubuntu-22.04`처럼 종료합니다.
[WSL 종료 명령](https://learn.microsoft.com/en-us/windows/wsl/basic-commands#shutdown)과
[Docker 그룹 적용 절차](https://docs.docker.com/engine/install/linux-postinstall/)를 참고하세요.

설치기는 `docker`가 계정의 기본 주 그룹과 다른 **현재 세션의 주 그룹**이면
초기에 중단합니다. `docker`를 보조 그룹으로 사용하는 일반 로그인은 이 거절 대상이 아닙니다.
`sg docker`·`newgrp docker`는 UID를 유지하더라도 주 GID와 새 파일의 그룹을 바꿀 수 있습니다.
UID가 같아 소유자 권한으로 접근할 수 있는 경우도 있지만, 일반 로그인과 실행 신원·파일 그룹
조건이 달라지므로 설치·bootstrap·파싱·적재는 계정의 기본 주 GID로 실행합니다. 이 초기 검사는
안내 기준에 맞춰 새 설치 실행을 차단하는 것이며, 이미 진행 중인 작업을 일괄 취소하라는 뜻은 아닙니다.
`sg/newgrp` 셸은 종료하고 일반 로그인 상태에서 계속하세요. 기존 산출물의 소유권을 자동으로 일괄 변경하거나 파일을 삭제해 우회하지 않습니다.
이미 다른 신원으로 만든 산출물이 있다면 경로·소유 UID/GID를 확인하고 사용자와 복구 범위를 정합니다.

재로그인 전 `sg`·`newgrp`가 필요한 경우에도 `id`·`docker info` 같은 **조회에만** 사용합니다.
`sg`로 실행한 조회만 성공해도 이미 실행 중인 에이전트의 그룹 목록은 그대로입니다.
설치기를 실행할 에이전트를 새 로그인 세션에서 다시 시작하고, 그 세션의 그룹과 Docker 접근을 확인하세요.

<a id="docker-daemon-start"></a>

#### Engine daemon 기동 여부 확인

프록시·회사 CA가 필요한 망은 [4.1절](#41-접속-대상과-프록시)·[4.2절](#42-회사-ca를-신뢰-저장소에-등록한다)을 먼저 준비합니다.
수동 기동은 **프록시가 없으면 아래 `sudo dockerd`**, 프록시가 있으면 **4.1절의 `sudo env … dockerd`**를 사용합니다.

**Engine daemon을 기동합니다.** Ubuntu를 다시 연 뒤 `cat /proc/1/comm`으로 분기합니다.
이미 일반 `docker info`가 성공하면 실행 중인 daemon을 그대로 사용합니다. 실패했다면 그룹과
연결 context를 먼저 확인하고, `pgrep -a -x dockerd`로 중복 기동 여부도 확인합니다.
**`pgrep`에 프로세스가 하나라도 나오면 아래 수동 기동 명령을 건너뜁니다.**
이 경우에는 선택한 context·socket·현재 세션의 접근 권한을 확인합니다. 설정 변경으로 재시작이
필요하면 4.1절의 정상 종료 절차를 따르고, 대상 PID가 사라진 뒤 한 터미널에서만 다시 기동합니다.
`pkill dockerd` 직후 새 daemon을 시작하거나 PID 파일을 삭제하는 방식은 사용하지 않습니다.

- 출력이 `systemd`이면 사용자가 다음을 실행합니다.

  ```bash
  if pgrep -a -x dockerd; then
    printf '%s\n' 'dockerd가 이미 실행 중입니다. 서비스 기동을 생략하고 관리 방식·context를 확인하세요.'
  else
    sudo systemctl enable --now docker
  fi
  ```

- 출력이 `init` 등으로 `systemd`가 아니면, 별도 Ubuntu 터미널에서 다음을 실행하고
  터미널을 유지합니다. 설치와 에이전트 작업은 다른 Ubuntu 터미널에서 진행합니다.

  ```bash
  if pgrep -a -x dockerd; then
    printf '%s\n' 'dockerd가 이미 실행 중입니다. 새 기동을 생략하고 context·접근 권한을 확인하세요.'
  else
    sudo dockerd
  fi
  ```

  daemon은 이 터미널의 전경에서 실행되며, 비밀번호 입력과 기동 오류를 바로 확인할 수 있습니다.
  기동 명령을 `&`로 백그라운드에 보내지 않습니다. WSL 종료·재시작 뒤에는
  이 수동 기동을 다시 수행합니다. `service docker start`가 `unrecognized service`로 끝나면
  이 경로를 사용합니다. 회사가 systemd 사용을 허용하면 [Microsoft의 systemd 설정](https://learn.microsoft.com/en-us/windows/wsl/systemd)에
  따라 기존 `/etc/wsl.conf`를 보존해 설정하고, 재시작 후 systemd 경로로 관리할 수도 있습니다.

기동 방식의 기준은 [Docker daemon 시작 안내](https://docs.docker.com/engine/daemon/start/)입니다.
DB 데이터의 기본 저장 위치는 `/var/lib/docker`이며, 기존 daemon 설정을 유지하고 임시 경로에
DB를 만들지 않습니다.

<a id="docker-ready"></a>

#### 공통 완료 확인: 설치기를 실행할 바로 그 세션

새로 로그인한 일반 사용자 터미널과 설치기를 실행할 에이전트 세션에서 다음을 확인합니다.

```bash
id -u
id -g
id -g "$(id -un)"
id -G
id -nG
docker info --format 'daemon={{.ID}} root={{.DockerRootDir}}'
docker compose version
```

두 `id -g` 결과가 같고 현재 세션에 `docker` 보조 그룹이 반영되어야 합니다.
Desktop 경로에서 socket 접근에 `docker` 그룹이 필요하지 않다면, 주 그룹을 바꾸지 않은 일반
사용자 세션에서 위 Docker 명령의 성공으로 접근을 확인합니다.

**두 Docker 명령이 모두 성공해야** 다음 절로 갑니다. `docker --version`은 클라이언트의
존재만 확인합니다. `sudo docker info`만 성공하거나 `id 사용자명`에만 그룹이 보이는 상태는
현재 에이전트의 접근 확인을 대신하지 않습니다. `permission denied`는 현재 세션의 그룹·socket
권한을, `Cannot connect`는 선택 context·daemon 기동을 확인합니다. Compose 준비는 Desktop의
WSL Integration 또는 경로 B의 설치 계열에 맞는 패키지를 확인합니다.

`Daemon has completed initialization`·`API listen`은 daemon이 기동했다는 로그입니다.
설치기를 실행할 일반 사용자의 접근·Compose 준비는 위 두 Docker 명령으로 확인하고,
신규 구축의 빈 DB·포트 조건은 1절에서 별도로 확인합니다. `--preview`는 Docker 연결 전에
범위·자원을 조회할 수 있으며, 그 성공을 Docker 준비 완료로 해석하지 않습니다.

설치기는 Docker 설치·그룹 변경·daemon 기동을 수행하지 않습니다. `doctor`의 daemon FAIL이나
소량 검증의 `fresh Docker namespace required` 오류가 나면, 먼저 **그 실패를 낸 세션**에서
같은 `docker info`가 성공하는지 확인합니다. 오류에 표시된 자원을 `docker container inspect <이름>`·
`docker volume inspect <이름>`으로 조회해 접근 실패와 기존 자원 존재를 구분하고, 1절의 빈 DB·포트 조건을 대조합니다.

### 2.3 자원과 저장 위치를 확인한다

| 항목 | 기준과 확인 방법 |
|---|---|
| Python | 검증 기준 3.10.12. 설치기의 기본 대상은 3.10이며 `PYTHON=python3.10`으로 선택합니다. 다른 판본을 시험할 때만 `ALLOW_UNTESTED_PYTHON=1`을 사용합니다. 3.10 미만은 실행하지 않습니다 |
| GPU | CPU 임베딩과 RTX 5070 Ti 16 GiB의 GPU 임베딩을 실측했습니다. GPU 상태는 `nvidia-smi`와 doctor로 확인하며, 드라이버 조건은 아래 설명을 따릅니다 |
| RAM·VRAM | 호스트와 WSL·Docker에서 사용할 수 있는 메모리를 확인합니다. 선택한 자료를 처리하면서 실제 사용량과 남은 여유를 확인합니다 |
| 패키지·모델 실측 | Python 3.10.12의 새 CPU 전용 환경에서 고정 패키지 28개와 의존성을 검증했습니다. 다운로드한 76개 휠은 337,614,717바이트이며, pip를 포함해 77개 패키지를 설치했습니다. venv·휠·pip 캐시의 실제 할당량 합계는 약 1.86 GB였습니다. 별도로 검증한 고정 BGE-M3 10파일은 총 2,293,315,801바이트(약 2.29 GB)입니다. 원문·Docker 이미지·DB 공간은 추가로 필요합니다 |
| 처음 소량 검증 | 5.1절의 `--smoke`는 TS·회의·기고문·CR·TR·메일의 고정 대표 입력으로 실행하며, 실제 업무용 범위는 5.2절에서 별도로 선택합니다 |

**사내 WSL2 설치 사례**에서는 systemd가 없어 Docker 데몬을 프록시 설정과 함께 직접 시작하고
`no_proxy`에 `localhost,127.0.0.1`을 포함했습니다(4.1절). 소량 검증과 TS 한 건의 구축을 마쳤습니다.
당시에는 CPU 구축에 `SPECTRA_GPU_REST=0`을 직접 지정했습니다. 현재는 CPU 기본값이 0입니다.
PDF 렌더링 도구가 없어 수식과 표는 눈으로 대조하지 못했습니다. 원본과 대조하려면 PDF 뷰어나
`pdftoppm`을 준비하세요.

GPU를 사용하려면 기본 torch 휠의 CUDA 13.0 빌드를 지원하는 드라이버가 필요합니다.
Windows에서는 [Docker GPU 안내](https://docs.docker.com/desktop/features/gpu/)의
NVIDIA Windows 드라이버·WSL 커널 조건을 따르세요. GPU가 없으면 CPU로 실행할 수 있으며,
CPU 처리 시간은 사용할 PC나 서버에서 선택한 자료로 측정합니다.

**CPU를 사용할 때는 `--profile cpu`를 선택합니다.** 공식 CPU 전용 torch 휠을 사용하며,
나머지 패키지의 고정 판본은 GPU 경로와 공유합니다. 지원 환경은 CPython 3.10·Linux x86_64·
glibc 2.28 이상입니다. CPU 환경은 `scripts/common/bootstrap/.venv-cpu`, GPU 환경은 `scripts/common/bootstrap/.venv`에
따로 설치합니다. CPU 프로필은 CUDA 의존 패키지가 섞인 환경을 거절하며 CPU 장치로 실행합니다.
`--allow-cpu`는 기존 GPU 패키지 환경에서 소량 검증의 CPU 실행을 허용할 때 사용합니다.

<a id="installation-target"></a>

**설치기를 실행하는 곳에 맞춰 `--target`을 선택하세요.** 미리보기부터 준비·실행·재개까지
실행 위치와 프로필, 자원 한도를 유지합니다.

| 실행 위치 | 설치 옵션 |
|---|---|
| 개인 PC | `--target pc`는 새 환경에서 CPU를 기본으로 사용합니다. `--profile`을 직접 지정하거나 기존 환경의 프로필을 사용할 수 있습니다. |
| 할당받은 서버 | 해당 서버의 독립 환경에서 `--target server`로 실행합니다. `--preview`부터 `--profile cpu` 또는 `--profile gpu`와 양수인 `--max-new-gb`·`--min-memory-gb`를 지정합니다. `--min-free-gb`는 선택 사항입니다. |

`--target`을 생략하면 기존 동작을 유지합니다. 프로필은 `--profile`, 환경변수 `SPECTRA_INSTALL_PROFILE`,
활성 상태이거나 하나만 있는 기존 환경 순으로 선택합니다. 어느 것도 지정되지 않은 새 설치에서
대상까지 생략하면 GPU를 사용합니다.

소량 검증 후에는 질문에 필요한 자료가 빠진 경우에만 [선택해 구축](#bounded-examples)합니다.
디스크 예산에는 원문 외에도 가상환경·모델·다운로드 캐시·압축 해제 임시 파일·Docker 이미지와
DB 공간을 포함하세요. 첫 실행에서 확인한 사용량과 처리 시간을 바탕으로 다음 범위를 정합니다.

WSL의 Linux 파일시스템 아래 작업 폴더를 만듭니다. 예시는 `~/work`이며, Windows에서 받은
압축본은 `/mnt/c/...`에서 읽어 이 폴더에 풉니다. Windows 다운로드 폴더에서 그대로 구축하지
않도록 아래 명령에서 작업 위치를 구분합니다.

```bash
mkdir -p ~/work
cd ~/work
df -h .
free -h
nproc
docker info --format '{{.DockerRootDir}}'
```

WSL Ubuntu의 작업 디스크와 선택한 daemon의 데이터 디스크 모두 여유 공간을 확인합니다.
Desktop은 Windows의 데이터 디스크 위치도 확인하고, WSL 내부 Engine은 위 `DockerRootDir`이
있는 Linux 파일시스템의 여유 공간을 확인합니다.
`free -h`는 현재 Linux·WSL 환경에서 관측한 메모리입니다. Windows·WSL·Docker의 실제
할당량이나 공유 서버에서 이 작업에 허용된 양과 다를 수 있습니다. 호스트의 사용량과
관리자 설정, 읽을 수 있는 컨테이너 제한을 함께 확인하세요. 이번 작업에 허용할 RAM·디스크·시간을
정하는 방법은 [자원 예산 안내](internal_agent_workflow.md#resource-budget)를 따릅니다.

**서비스 시작·대량 적재 전 점검:** 여러 WG의 Neo4j, 중복 Qdrant, 적재·임베딩 작업을
동시에 실행하면 메모리 사용량이 누적됩니다. Windows 작업 관리자와 WSL의 `free -h`·
`/proc/pressure/memory`, `docker ps -a`·`docker stats --no-stream`으로 현재 자원을 확인하세요.
시스템 전체의 여유 메모리와 함께 개별 프로세스·컨테이너의 제한도 확인합니다.
여유 메모리 한 번의 조회만으로 다음 작업의 메모리 사용량을 판단하지 않습니다.

현재 단계에 필요한 **선택 WG의 Neo4j와 WG들이 공유하는 Qdrant 한 개**만 사용합니다.
Neo4j는 등록된 컨테이너 이름·포트·볼륨을, Qdrant는 공용 Compose 설정을 대조하세요.
처음에는 작은 회의·문서 범위로 한 배치씩 실행하고, 단계 사이에 사용량과 압박을 다시 확인합니다.
여유가 줄거나 응답 지연·반복 종료가 생기면 추가 기동·적재를 멈추고 동시 작업 수를 줄입니다.
검증 후에는 자신이 시작한 임시 서비스만 종료하고 기존 DB와 영구 볼륨은 보존합니다.
Neo4j를 중지할 때는 정상 종료를 기다리도록 유예를 60초로 지정합니다. 아래 이름은 이번
작업에서 시작한 컨테이너로 바꿉니다.

```bash
NEO_CONTAINER='이-작업에서-시작한-Neo4j-컨테이너'
docker stop -t 60 "$NEO_CONTAINER"
docker inspect --format '{{json .State}}' "$NEO_CONTAINER"
docker logs --tail 50 "$NEO_CONTAINER"
```

종료 로그의 `Stopped.`와 `ExitCode=0`을 함께 확인합니다. 기본 정지 유예 안에 종료가 끝나지
않으면 Docker가 강제 종료할 수 있습니다([Docker 정지 명령](https://docs.docker.com/reference/cli/docker/container/stop/)).
종료 코드 137만으로 메모리 부족을 단정하지 말고, 정지 직후 발생했다면 `.State.OOMKilled`와
종료 로그를 함께 확인하세요. 60초 뒤에도 정상 종료가 확인되지 않으면 대량 적재·자원 상태를
점검하고 다음 정지의 유예를 조정합니다. 볼륨은 유지합니다.
Claude Code·Codex와 하위 에이전트의 명령별 점검을 포함한 상세 절차는
[메모리와 서비스 점검](internal_agent_workflow.md#resource-safe-execution)을 따릅니다.

메모리 부족으로 프로세스가 `Killed`·종료 코드 137로 끝나면 해당 단계 로그와
Windows·WSL의 메모리 사용량을 확인합니다. 이후 허용된 자원 배분이나 해당 처리 코드의
배치·worker 설정을 조정합니다. 처음에는 작은 실행에서 소요 자원을 확인한 뒤 범위를 넓히세요.

소량 검증·범위 미선택·부분 범위에서 `doctor`의 디스크 `WARN`은 현재 가용 공간을 보여 줍니다.
최대 사용량은 아직 측정 전이므로 디스크 예산과 실제 사용량을 비교하세요. 가용 RAM은
`[memory]` 항목에서 확인합니다.

설치기에서 Python·패키지를 준비하고 그 가상환경 Python의 절대 경로를
`PY`로 지정합니다. 고정 모델을 받기 전에는 다음 명령으로 소량 검증 환경을 점검합니다.

```bash
"$PY" -B scripts/common/bootstrap/doctor.py --no-network --smoke --plan
```

`--no-network`는 외부 접속 검사를 생략합니다. `--plan`은 캐시에 없는 고정 모델을 `WARN`으로
표시합니다. 모델을 받은 뒤에는 위 명령에서 `--plan`만 빼고 다시 점검합니다. 이때 모델이 없으면
`FAIL`입니다. 두 명령 모두 모델을 내려받지 않습니다.

기존에 저장된 범위가 있어도 `--smoke`는 소량 검증 기준으로 점검합니다.
이 옵션은 환경 점검용이며 smoke 구축 자체는 설치기 5.1절의 명령으로 수행합니다.

<a id="release-source"></a>

## 3. 전달 파일을 받고 저장소 루트로 이동

소스는 공개 Git, 회사에서 운영하는 Git, 또는 배포용 압축본으로 받습니다. 원문·파싱 결과·DB·모델은
각 PC에서 준비합니다. 배포 매니페스트에는 포함된 소스 파일과 식별정보가 기록돼 있습니다.

**공개 Git에서 받을 때**는 Ubuntu 터미널에서 `git clone https://github.com/spectra-ontology/spectra.git`을
실행하고 `cd spectra`로 이동합니다. [3.3절의 배포 파일 확인](#release-source-check)으로 이어가세요.
회사 Git의 주소와 접근 권한은 배포 담당자에게 받습니다. 지정받은 브랜치나 태그가 있다면 그 판본을 사용하세요.

### 3.1 압축본을 받은 경우

압축본과 같은 이름의 `.sha256` 파일을 함께 받습니다. 다음 변수의 Windows 계정 부분은 자신의
실제 다운로드 폴더로 바꿉니다. `spectra-install`은 아직 없는 새 폴더를 사용합니다.

```bash
SPECTRA_DELIVERY_DIR='/mnt/c/Users/Windows계정/Downloads'
(cd "$SPECTRA_DELIVERY_DIR" && sha256sum -c spectra-internal.tar.gz.sha256) || exit 1
mkdir -p ~/work && cd ~/work || exit 1
mkdir spectra-install || exit 1
tar -xzf "$SPECTRA_DELIVERY_DIR/spectra-internal.tar.gz" -C spectra-install || exit 1
cd spectra-install/spectra || exit 1
pwd
test -e .git && test -f scripts/common/bootstrap/install.sh || exit 1
```

해시 검사에서 `OK`가 나온 뒤에 풉니다. 다른 이름의 전달본이면 담당자가 제공한 압축 파일명과
해시 파일명을 같이 사용합니다. 압축본 안의 `.git`은 개발 이력·커밋·원격 설정이 없는 유효한 빈
Git 저장소입니다. 숨김 파일과 빈 디렉터리를 포함한 폴더 전체를 유지합니다.
검사·압축 해제·폴더 이동 중 실패하면 해당 셸에서 중단합니다. 실패한 설치 폴더를 그대로 재사용하지
말고 원인을 해결한 뒤 새 빈 폴더에서 다시 시작하세요.

### 3.2 사내 Git에서 받는 경우

비공개 저장소의 읽기 권한을 받은 계정으로 Git 인증을 준비한 뒤 사용합니다.
지정된 사내 Git 주소를 사용합니다. 이미 지정한 버전을 받은 저장소가 있다면 그 폴더에서
시작합니다. 권한 오류가 나면 같은 계정으로 브라우저의 저장소 접근과 WSL Git의 인증을
확인합니다. GitHub HTTPS 인증은
회사에서 승인한 credential helper 또는 접근 토큰으로 준비하고, 토큰을 clone URL이나
명령 기록에 넣지 않습니다. SSO를 적용한 조직으로 옮긴 경우 해당 조직의 토큰·SSH 키
승인도 확인합니다. [GitHub 인증 안내](https://docs.github.com/en/get-started/git-basics/about-remote-repositories)를
따르며, 아래 clone은 Ubuntu 터미널에서 WSL의 `~/work`에 직접 수행합니다.
`SPECTRA_INSTALL_DIR`에는 아직 사용하지 않은 폴더 이름을 지정합니다. 새 배포본을 받는 동안
기존 저장소의 로컬 커밋·설정·실행 결과는 기존 위치에 보존됩니다.

```bash
SPECTRA_REPO_URL=''             # 전달받은 사내 Git 주소 입력
SPECTRA_RELEASE_REF=''          # 별도 지정받은 브랜치 또는 태그, 없으면 기본 브랜치
SPECTRA_INSTALL_DIR='spectra-release'
: "${SPECTRA_REPO_URL:?사내 Git 주소를 입력하세요}"
mkdir -p ~/work && cd ~/work || exit 1
if [ -e "$SPECTRA_INSTALL_DIR" ] || [ -L "$SPECTRA_INSTALL_DIR" ]; then
  printf '아직 사용하지 않은 폴더 이름을 지정하세요. 현재 이름은 %s입니다.\n' "$SPECTRA_INSTALL_DIR" >&2
  exit 1
fi
release_args=()
if [ -n "$SPECTRA_RELEASE_REF" ]; then
  release_args=(--branch "$SPECTRA_RELEASE_REF")
fi
git clone "${release_args[@]}" -- "$SPECTRA_REPO_URL" "$SPECTRA_INSTALL_DIR" || exit 1
cd "$SPECTRA_INSTALL_DIR" || exit 1
pwd -P
test -e .git && test -f scripts/common/bootstrap/install.sh || exit 1
```

웹의 일반 소스 ZIP 다운로드는 `.git`을 포함하지 않을 수 있으므로 이 안내에서는 `git clone` 또는
담당자가 검증한 설치용 압축본을 사용합니다. Git 인증은 회사 저장소 정책으로 준비합니다.

<a id="release-source-check"></a>

### 3.3 설치기의 배포 파일 확인

받은 저장소 루트에서 [5.1절의 소량 검증 미리보기](#51-대표-자료로-소량-구축을-검증한다)를
실행합니다. 설치기가 배포 매니페스트에 기록된 파일의 경로·크기·내용을 읽기 전용으로 검사합니다.
미리보기가 정상 종료하면 같은 폴더에서 소량 검증의 다음 단계로 진행합니다.

파일이 일치하지 않으면 오류에 표시된 저장소 경로와 파일을 확인합니다. Git에서 받았다면
`git rev-parse --short HEAD`와 `git status --short --untracked-files=no`로 현재 버전과 수정된
파일을 확인합니다. 로컬 수정, 파일 누락 또는 줄바꿈 변환이 있다면 기존 폴더를 보존하고
새 폴더에 받습니다. 공개 Git은 [3절의 공개 저장소 명령](#release-source), 사내 Git은
[3.2절의 사내 저장소 명령](#32-사내-git에서-받는-경우)을 사용합니다.
동일한 버전이 필요하면 해당 브랜치·태그를 지정합니다.
압축본은 [3.1절](#31-압축본을-받은-경우)대로 새 폴더에 풉니다. 새 폴더에서 미리보기를
다시 실행합니다. 깨끗하게 받은 배포본에서도 같은 파일이 실패하면 배포 담당자에게
브랜치·태그, 커밋 ID와 오류에 표시된 파일 경로를 전달합니다.

## 4. 네트워크·CA·승인 CLI 준비

다운로드와 승인 에이전트 연결에 필요한 경로를 준비합니다. 이 절의 CA(Certificate Authority)는
TLS 인증서를 발급·검증하는 인증기관을 뜻합니다. 회사 TLS 중계가 있다면 사내 인증서를
신뢰하도록 설정하고, 프록시를 사용하는 망에서는 외부 접속과 로컬 DB 접속을 구분하세요.

### 4.1 접속 대상과 프록시

| 대상 | 용도 |
|---|---|
| `www.3gpp.org` | 회의·TS·TR·CR 공식 원문 |
| `portal.3gpp.org` | 공식 release 목록과 CR 목록 |
| `list.etsi.org` | 메일 아카이브와 본문; 첨부의 실제 주소도 사용 |
| `pypi.org`, `files.pythonhosted.org` 또는 사내 패키지 저장소 | 고정 Python 패키지와 간접 의존성 |
| `download.pytorch.org`, `download-r2.pytorch.org` | CPU 프로필에 고정한 PyTorch wheel |
| `huggingface.co`와 해당 서비스가 연결하는 파일 저장 주소 | 고정 `BAAI/bge-m3` 모델 최초 수신 |
| Ubuntu 패키지 저장소 또는 사내 미러 | OS 도구, 경로 B의 `docker.io`·`docker-compose-v2` |
| `download.docker.com` | Docker 공식 저장소로 Engine을 설치할 때의 패키지. 차단된 망은 2.2절 경로 B의 Ubuntu 저장소 사용 |
| `get.docker.com` | Docker 편의 설치 스크립트의 배포 주소. 이 안내의 Ubuntu 저장소 경로에서는 사용하지 않음 |
| Docker Hub | 잠긴 digest의 Neo4j 5.26.0·Qdrant 1.16.3 이미지 |
| 회사 승인 에이전트의 서비스 | 별도 CLI의 인증·판정 자동 호출과 보고서 등 기능 실행 |

선택 자료·패키지·모델 수신에 필요한 접속을 준비합니다. 별도 판정 호출을 선택할 때는 해당
CLI의 서비스 접근도 확인합니다. 로컬 임베딩은 가중치를 받은 뒤 PC에서
수행하며 외부 임베딩 API나 OpenRouter 키를 설치 조건으로 두지 않습니다.
`doctor.py`는 저장된 범위를 기준으로 필요한 원문 사이트를 점검합니다. 범위가 아직 없으면
공통 준비 사이트를 확인합니다. `doctor.py --smoke`는 일반 접속 점검에 더해 실제 Phase-10
수집기와 같은 HTTP GET으로 대표 3GPP 회의 폴더 목록을 확인합니다. 성공은 해당 목록에
대한 결과이며, 나머지 원문과 목록은 각 수집 단계에서 확인합니다. `--no-network`를
지정하면 목록을 포함한 외부 접속 검사를 생략합니다.

패키지와 이 절의 프록시, 4.2절의 CA 설정을 준비한 뒤 설치를 실행할 WSL 터미널에서
배포본 루트로 이동해 아래 명령을 실행합니다. 이 명령은 회의 목록에 접속합니다.
`doctor.py`의 `--plan`은 모델이 아직 없으면 경고만 표시하며 모델을 받지 않습니다.

```bash
PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python" # GPU 프로필은 scripts/common/bootstrap/.venv/bin/python
"$PY" -B scripts/common/bootstrap/doctor.py --smoke --plan
```

3GPP·ETSI 자료를 수집하는 Python 코드의 공통 클라이언트 식별자(User-Agent)는 `SPECTRA/1.0`입니다.
회사에서 별도 식별 레이블을 지정한 경우에만 저장소 루트의 `.env` 또는 셸 환경에
`SPECTRA_HTTP_USER_AGENT="SPECTRA/1.0 (approved-label)"` 형식으로 넣습니다.
괄호 안에는 영문자·숫자·점·밑줄·하이픈을 1~40자로 넣을 수 있습니다. 셸에서 설정할 때는
명령 앞에 `export`를 붙입니다. 두 곳에 설정하면 셸 값이 우선합니다. 설치기는 잘못된 형식을
찾으면 입력 값을 표시하지 않고 중단합니다. 프록시 인증과 TLS 검증은 이 설정과 별개로
회사에서 승인한 방식을 그대로 사용합니다.

프록시가 필요한 경우에만 실제 주소로 설정합니다. 프록시가 없는 망에서는 아래 두 프록시 변수를
새로 설정할 필요가 없습니다.

```bash
export http_proxy='http://프록시주소:포트'
export https_proxy='http://프록시주소:포트'
export no_proxy="localhost,127.0.0.1${no_proxy:+,${no_proxy}}${NO_PROXY:+,${NO_PROXY}}"
export NO_PROXY="$no_proxy"
```

기존 `no_proxy`·`NO_PROXY`의 사내 주소 목록을 함께 유지하고 `localhost,127.0.0.1`을 추가합니다.
두 변수는 같은 값으로 설정해 클라이언트별 대소문자 우선순위 차이를 없앱니다.
Qdrant·Neo4j의 로컬 요청이 회사 프록시로 나가지 않도록 합니다. 이미지 다운로드는 Docker
클라이언트가 아니라 daemon이 수행하므로, daemon의 프록시도 별도로 준비합니다. Desktop은
[Desktop 프록시 설정](https://docs.docker.com/desktop/settings-and-maintenance/settings/#proxies)을,
Engine은 [daemon 프록시 설정](https://docs.docker.com/engine/daemon/proxy/)을 따릅니다.
다음은 2.2절 경로 B의 **일반(rootful) Engine을 설치한 뒤** 적용하는 절차입니다. 기존 `daemon.json`·서비스 drop-in·
실행 옵션을 먼저 확인해 보존합니다. daemon 설정·CLI 프록시 옵션은 환경변수보다 우선하므로
서로 다른 값을 중복 지정하지 않습니다. 셸의 export가 `sudo dockerd`나 systemd 서비스에
자동 전달된다고 가정하지 않습니다. Ubuntu 저장소를 써도 Docker Hub 이미지 수신은 별도로 필요합니다.

**systemd 서비스:** 사용자가 아래 파일을 편집하고 기존 항목에 승인된 값을 병합합니다.

```bash
sudo mkdir -p /etc/systemd/system/docker.service.d
sudoedit /etc/systemd/system/docker.service.d/http-proxy.conf
```

파일 내용의 꺾쇠괄호 부분은 승인된 값으로 바꿉니다. 이는 systemd 파일이며 셸 변수는 자동 확장되지 않습니다.
`NO_PROXY`에는 기존 사내 제외 목록과 `localhost,127.0.0.1`을 함께 넣습니다.

```ini
[Service]
Environment="HTTP_PROXY=<승인된-HTTP-프록시-URL>"
Environment="HTTPS_PROXY=<승인된-HTTPS-프록시-URL>"
Environment="NO_PROXY=<기존-사내-제외목록,localhost,127.0.0.1>"
```

프록시 URL의 비밀번호·토큰은 채팅·실행 기록·Git에 남기지 않습니다. 인증이 필요한 망은 담당자의
승인된 인증 방식을 사용합니다. 위 파일과 서비스 환경을 조회한 출력도 민감값을 포함할 수 있으므로
그대로 공유하지 않습니다. systemd에서 URL의 `%`는 `%%`로 적는 등
[공식 escaping 규칙](https://docs.docker.com/engine/daemon/proxy/#systemd-unit-file)을 따릅니다.

재시작은 그 daemon의 컨테이너·업무에 영향을 줄 수 있습니다. 사용자가 대상이 선택한 WSL Engine인지,
진행 중인 작업을 중단해도 되는지 확인한 뒤 아래를 실행합니다. Desktop이나 다른 daemon은 건드리지 않습니다.

```bash
sudo systemctl daemon-reload
sudo systemctl restart docker
```

**systemd가 없는 수동 기동:** 2.2절의 context·`DOCKER_HOST`·`pgrep -a -x dockerd` 확인으로
대상 daemon과 중복 여부를 먼저 확인합니다. 실행 중인 daemon이 있다면 사용자가 서비스 영향을
확인합니다. 전경 기동은 시작 터미널의 Ctrl+C로, 기존 백그라운드 기동은 관리 담당자가 확인한
대상 PID에 SIGTERM을 보내 정상 종료를 요청합니다. 종료 로그와 `pgrep -a -x dockerd`를 다시 확인합니다.
시작 전에 확인한 대상 PID가 목록에서 사라진 뒤 재기동하며, 남아 있다면 기다리거나 관리 담당자에게
넘깁니다. 다른 daemon이 보이면 그 역할을 확인하고 유지합니다. 종료 중 새 daemon을 띄워 같은
socket·PID 파일·데이터 경로를 두 프로세스가 사용하게 하지 않습니다. 관리 방식과 대상 PID를 확인할 수 없으면
담당자에게 넘기고, 프로세스 일괄 종료나 stale PID 파일 자동 삭제로 우회하지 않습니다.

프록시가 필요한 망에서는 4.1절의 승인된 `http_proxy`·`https_proxy`·`no_proxy`를 설정한
**같은 별도 Ubuntu 터미널**에서 다음처럼 명시적으로 전달합니다. 자격증명이 든 URL은 명령 인자나
프로세스 조회에 나타날 수 있으므로 이 예시에는 넣지 말고 담당자의 승인된 인증 방식을 사용합니다.

```bash
if pgrep -a -x dockerd; then
  printf '%s\n' '기존 dockerd의 종료가 확인되지 않아 새 기동을 생략합니다. 대상 PID와 종료 로그를 확인하세요.'
else
  sudo env HTTP_PROXY="${http_proxy:?4.1절의 HTTP 프록시를 먼저 설정하세요}" \
    HTTPS_PROXY="${https_proxy:?4.1절의 HTTPS 프록시를 먼저 설정하세요}" \
    NO_PROXY="${no_proxy:?4.1절의 프록시 제외 목록을 먼저 설정하세요}" dockerd
fi
```

이 터미널을 유지해 daemon을 **전경**에서 실행하고, 설치·에이전트는 다른 일반 사용자 터미널에서
진행합니다. 프록시가 없는 망은 이 명령 대신 2.2절의 `sudo dockerd`를 사용합니다.
기존 백그라운드 기동과 위 전경 기동을 동시에 실행하지 않습니다. CA도 필요한 망은 4.2절을
함께 준비해 재시작을 한 번으로 합칠 수 있습니다. 마지막으로 실제 설치 세션에서
[Docker 공통 완료 확인](#docker-ready)을 다시 수행합니다.

### 4.2 회사 CA를 신뢰 저장소에 등록한다

회사 TLS 중계가 있으면 사용자는 사내 담당자가 제공한 CA를 Ubuntu와 선택한 Docker daemon의
신뢰 경로에 등록합니다. Ubuntu용 PEM 인증서 한 개를 `.crt`로 받은 경우의 예시는 다음과 같습니다.
실제 인증서 경로를 지정하며 비밀 키 파일을 이 위치에 넣지 않습니다.

```bash
sudo cp /실제/회사-인증서.crt /usr/local/share/ca-certificates/company-ca.crt
sudo update-ca-certificates
export REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
export PIP_CERT=/etc/ssl/certs/ca-certificates.crt
```

`requests`는 `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE`, pip는 `PIP_CERT`, urllib/httpx는
`SSL_CERT_FILE`을 사용합니다. 설치기는 명시한 설정을 존중하고 Ubuntu 시스템 CA를 기본으로
연결합니다. `aria2c`에도 명시한 공개 CA 묶음을 전달합니다. TLS 검증을 끄는 설정은 거절합니다.

npm 설치나 Node.js 기반 도구에서 인증서 오류가 나면, 위 Python 설정과 별도로
[Node.js의 추가 CA 설정](https://nodejs.org/learn/http/enterprise-network-configuration#adding-additional-ca-certificates)을
확인합니다. 회사 CA가 등록된 Ubuntu에서는 `export NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt`로
공개 인증서 묶음을 지정할 수 있습니다. 이 변수는 Node 프로세스를 시작하기 전에 설정합니다.

Docker 이미지 수신에 필요한 CA는 **daemon이 registry에 접속하기 전** 준비합니다.
Desktop은 [호스트 CA 등록](https://docs.docker.com/engine/network/ca-certs/)의 Windows 신뢰 저장소와
Desktop 설정을 사용합니다. WSL Ubuntu에 CA를 넣는 것만으로 Desktop의 신뢰가 바뀌지는 않습니다.

WSL2 Engine은 daemon이 실행되는 **같은 Ubuntu**의 시스템 CA를 사용합니다. 위 `.crt` 등록은
[Ubuntu 공식 절차](https://documentation.ubuntu.com/server/how-to/security/install-a-root-ca-certificate-in-the-trust-store/)를
따릅니다. Linux Engine의 registry CA는 시스템 CA와 병합되므로, 시스템 저장소가 이미 신뢰하는
회사 CA를 모든 registry 디렉터리에 중복 복사할 필요는 없습니다.
특정 사설 registry의 전용 CA가 필요한 경우에만 담당자가
[registry별 인증서 설정](https://docs.docker.com/engine/security/certificates/)에 따라 추가합니다.

일반 Engine의 디렉터리는 `/etc/docker/certs.d/<registry-host[:port]>/`입니다.
기본 HTTPS 443으로 접속하는 주소는 디렉터리 이름에서 포트를 생략하고, 실제로 지정한 별도 포트는
포함합니다. 회사 주소를 예제에 고정하지 말고 담당자가 확인한 실제 registry 주소를 사용합니다.
CA는 PEM 형식의 `ca.crt` 등 `.crt` 확장자로 두며, 클라이언트 인증서용 `.cert`와 구분합니다.
회사 CA와 함께 받은 비밀 키를 CA 파일로 복사하지 않습니다. 컨테이너 내부 앱의 별도 HTTPS 통신은
해당 이미지·컨테이너 신뢰 저장소도 필요할 수 있으며 호스트 CA 등록과 구분합니다.

CA 변경을 daemon에 반영하려면 사용자가 4.1절과 동일하게 서비스 영향을 확인하고 선택한 기동
방식으로 다시 시작합니다. 셸의 CA 변수만으로 daemon의 신뢰가 바뀌지는 않습니다.
재기동 뒤 일반 사용자 설치 세션에서 [Docker 공통 완료 확인](#docker-ready)을 수행하고,
설치기의 고정 digest 이미지 수신을 확인합니다. 인증서 오류가 나면 담당자가 승인한 CA·주소·
신뢰 경로를 수정하며, TLS 검증을 끄거나 임의 인증서를 만들지 않습니다.

#### 고정 이미지 수신을 먼저 확인할 때

`TLS handshake timeout`만으로 CA 오류나 회사의 고정 시간 정책을 단정하지 않습니다.
프록시·CA가 올바른 환경에서도 첫 연결 지연 뒤 재시도가 성공할 수 있습니다. 로그에서
인증서 검증 실패와 연결 시간 초과를 구분하고, 연결 지연이라면 **같은 고정 digest의 pull을 한 번만
더 시도**해 재현 여부를 확인합니다. 반복되면 선택 daemon의 프록시·CA·접속 허용과 실제 오류를
담당자와 확인하며 임의 태그로 교체하거나 인증서 검증을 끄지 않습니다.

설치 전에 이미지를 따로 받으려면, 4.1~4.2절을 준비한 일반 사용자 세션의 저장소 루트에서 다음을
실행합니다. 이 명령은 DB 컨테이너를 시작하지 않고 `images.lock.json`에 고정된 **Neo4j·Qdrant
두 이미지**만 받습니다. 네트워크·디스크를 사용하므로 이미지 수신을 수행할 때 선택합니다.

```bash
python3.10 -B - <<'PY_IMAGES'
import json
import subprocess
from pathlib import Path

images = json.loads(Path("scripts/common/infra/images.lock.json").read_text())["images"]
for name in ("neo4j", "qdrant"):
    subprocess.run(["docker", "pull", images[name]["reference"]], check=True)
PY_IMAGES
```

수신 실패 시 명령은 그 이미지에서 중단합니다. 일시적인 연결 지연으로 판단해 한 번 더 실행할
때도 같은 lock 파일을 유지합니다. Neo4j 볼륨 준비 단계의 명시적 pull은 일시 통신 오류에 한해 2초 뒤 한 번 자동 재시도합니다.
Qdrant Compose에는 이 자동 재시도가 적용되지 않으므로 위 선수신 경로로 따로 확인할 수 있습니다.
이미 같은 pull을 한 번 재시도했다면 재실행을 반복하기보다 남은 오류 원인을 확인합니다.

<a id="43-승인-cli를-준비한다"></a>

### 4.3 현재 대화와 별도 CLI를 구분한다

기본 설치·로컬 구축은 VS Code 등에서 연 현재 Claude Code·Codex 대화의 에이전트가 저장소를
읽고 명령을 실행하는 방식입니다. 회사 담당자는 망·CA·계정 정책을 안내하며, 관리자 권한이
필요한 준비는 [2.2절의 역할 구분](#22-docker를-연결한다)을 따릅니다.

| 진행할 작업 | 실행 방법 |
|---|---|
| `--preview`·`--plan`, bounded 자료 구축·`--smoke` | 현재 대화가 로컬 명령을 실행합니다. 별도 에이전트 CLI 호출은 0건입니다 |
| 전체 TR의 영향·WorkItem 판정 | [근거팩 작성·독립 검토](internal_agent_guide.md#tr-evidence-packet)의 산출물을 검증해 수용하거나, 승인 CLI로 작성·검토를 자동 호출합니다 |
| 보고서·답변 유지보수·조건 진단 | 현재 대화가 준비된 입력을 읽고 응답 파일을 작성합니다. 스크립트의 검증·재개 경로는 [에이전트 안내](internal_agent_guide.md)를 따릅니다 |
| 선택한 자동 위임 | 별도 CLI의 JSON 연결 또는 작업 전체의 task 연결을 준비합니다 |

#### 별도 CLI를 사용할 때 필요한 설정

자동 호출을 선택한 작업에는 회사에서 허용한 Claude Code 또는 Codex CLI를 Ubuntu에서
설치·인증합니다. SDK 설치나 현재 대화의 성공과 별도 CLI의 설치·인증은 각각 확인합니다.
업무 구축에서 자동 호출이 필요하면 설치 명령의 `--agent claude` 또는 `--agent codex`로 내장 연결을 고릅니다.
선택 순서는 **명시한 `--agent`, 환경변수 `SPECTRA_AGENT_RUNNER_CONFIG`, 저장소 루트 `.env`의
같은 항목**이며, 선택한 설정은 필요한 판정 단계에서 사용합니다. 사용자 지정 runner를 쓰면
`--agent`를 생략해 해당 설정을 유지합니다.
내장 설정은 `scripts/common/bootstrap/config/approved_agent_claude_json.json`과
`approved_agent_codex_json.json`이며, `argv`에 실행 파일·인자·JSON 응답 모드를 정의합니다.

CLI 설치 방식은 회사 지침을 따릅니다. [Claude Code 공식 설치 안내](https://code.claude.com/docs/en/setup#install-with-npm)의
npm 경로는 현재 Node.js 22 이상을 요구하며, 네이티브 설치 경로는 Node.js를 별도로 사용하지 않습니다.
설치한 CLI 판본의 요건을 확인하세요. 회사 프록시·`no_proxy`는 [4.1절](#41-접속-대상과-프록시),
회사 CA와 Node.js의 추가 CA는 [4.2절](#42-회사-ca를-신뢰-저장소에-등록한다)을 따릅니다.
Docker daemon의 프록시는 같은 4.1절에서 별도로 준비하고, 패키지의 Range 오류는
[10.1절](#wheel-full-download)을 따릅니다.

`PYTHON=python3.10`은 설치기에 사용할 Python을 고릅니다. 다음 변수는 목적에 따라 설정합니다.

| 환경변수 | 필요한 경우 |
|---|---|
| `SPECTRA_AGENT_RUNNER_CONFIG` | doctor 단독 실행·사용자 지정 연결에 사용할 **JSON 파일 경로**입니다. 파일 내용은 `{"argv": [...]}`이며 JSON 문자열을 변수에 넣지 않습니다. 설치기의 `--agent`는 내장 파일을 자동 선택합니다 |
| `SPECTRA_AGENT_MODEL` | 회사가 승인한 실제 모델 ID를 Claude/Codex의 `--model`로 전달합니다. 조직의 접근 정책은 그대로 적용됩니다 |
| `SPECTRA_AGENT_PROBE_BUDGET_SECONDS` | 연결 점검의 응답 지연을 확인한 경우 대기 예산을 조정합니다. 기본 합계 180초, 허용 범위 1~3600초이며, 예를 들어 `export SPECTRA_AGENT_PROBE_BUDGET_SECONDS=300`으로 설정합니다 |

모델 변수를 생략하면 기존 CLI의 모델 설정을 사용합니다. 점검 예산은 doctor의 연결 확인에
적용되며 업무 실행의 제한 시간과는 별개입니다.

#### 설정을 확인한 뒤 실제 연결을 점검한다

저장소 루트에서 별도 연결에 사용할 CLI의 경로와 버전을 확인한 뒤 준비 점검을 실행합니다.
Codex를 선택했다면 `claude`를 `codex`로, 설정 파일명을 `approved_agent_codex_json.json`으로 바꿉니다.

```bash
command -v claude
claude --version
SPECTRA_AGENT_RUNNER_CONFIG="$PWD/scripts/common/bootstrap/config/approved_agent_claude_json.json" \
  python3.10 -B scripts/common/bootstrap/doctor.py --agent-only --probe-agent
```

성공 기준은 `승인 CLI 설정`·`승인 CLI 실제 연결`의 `OK`, 마지막 `FAIL 0`, 명령 종료 코드 `0`입니다.
연결 점검은 도구 실행 없이 `ready=true`인 JSON 응답을 요청합니다. 업무의 파일 쓰기·명령·DB 접근
권한은 첫 업무 실행에서 별도로 확인합니다. JSON/task 연결과 조직의 도구 정책은
[에이전트 안내](internal_agent_guide.md#승인-cli-연결)를 따릅니다.

<a id="agent-connection-recovery"></a>

#### 연결 실패 시 확인 순서와 재실행

별도 CLI·adapter의 결과는 현재 VS Code 대화 상태와 구분하며, 표시된 실패 위치와 runner·관측 CLI 종료 코드를 함께 확인합니다.

| 점검 결과 | 다음 행동 |
|---|---|
| CLI 경로·버전 확인 실패 | 같은 Ubuntu 터미널의 설치 상태와 `PATH`를 확인합니다 |
| `승인 CLI 설정 FAIL` | 선택한 JSON 경로, `argv`의 실행 파일·adapter 경로, `--mode json` 설정을 확인합니다 |
| `cli_usage` | 실제 CLI의 `--version`·`--help`로 설치 판본과 연결 도구의 옵션을 대조합니다 |
| `nested_session` | 별도 자식 CLI 세션에 대한 실행 제한과 회사 정책을 확인합니다 |
| `local_process` | 현재 터미널의 `PATH`·runner 경로·로컬 파일 권한을 확인합니다 |
| `configuration` | 전달 입력과 선택한 모델 설정을 확인합니다 |
| `auth` | 해당 CLI의 로그인·회사 계정·조직·모델 접근 권한을 확인합니다 |
| `tls` | 4.2절의 CA와 해당 CLI가 사용하는 인증서 설정을 확인합니다 |
| `network`·`network_transient` | 같은 세션의 프록시·제외 도메인·DNS·접속 허용을 확인합니다. 일시 통신 오류는 자동 1회 재시도 후에도 실패하면 원인을 확인합니다 |
| `timeout` | 실제 접속 상태와 응답 지연을 확인한 뒤 필요하면 점검 예산을 조정합니다 |
| `unknown` | 알려진 오류 분류와 일치하지 않았다는 뜻입니다. 아래 직접 CLI 대조로 원인을 좁힙니다 |
| `response`·응답 JSON 오류 | 해당 호출의 JSON 응답 계약을 확인합니다. doctor 준비 점검은 `ready=true` 객체가 필요합니다 |

원인을 분류하지 못했으면 **같은 Ubuntu 터미널·계정·모델**로 승인 CLI를 직접 실행해 최소 준비
요청의 결과를 로컬에서 확인합니다. `SPECTRA_AGENT_MODEL`을 지정했다면 직접 실행에도 같은
`--model` 값을 적용합니다. 직접 실행은 성공하고 doctor만 실패하면 연결 도구의 인자·JSON 응답과
회사에서 요구하는 도구·자동 실행 정책을 [조직별 설정](internal_agent_guide.md#조직별-cli-설정)에서 대조합니다.
공유할 진단에는 실패 분류·실행 명령·종료 코드를 남기고, 계정·토큰·인증서 비밀 키는 제외합니다.

별도 CLI 점검의 최종 `FAIL`은 종료 코드 `1`입니다. 도구 화면에 `0`이
표시되면 원래 명령의 종료 코드를 직접 확인하고, 파이프나 래퍼의 마지막 명령 결과와 구분합니다.
일반 환경 점검과 `--plan` 결과는 별도 CLI 연결 결과와 각각 확인합니다.
자동 호출이 필요한 판정 단계에서 실패했다면 설정과 해당 단계 로그를 확인한 뒤
[8절](#8-중단실패와-재개)의 같은 범위·단계 재시도 절차를 따릅니다.

## 5. 소량 통합 검증과 실제 구축 범위

소량 검증은 대표 자료로 다운로드·파싱·KG·벡터 검색과 갱신 흐름을 확인합니다.
업무용 구축은 목적에 맞게 고른 자료를 개인 PC나 할당받은 서버에 준비합니다.
두 경로는 다음처럼 이어집니다.

```mermaid
flowchart TD
  A["1~4절: PC·소스<br/>접속 환경 준비"] --> B["5.1절: 대표 자료로<br/>소량 검증"]
  B --> C{"첫 질문에 필요한<br/>자료가 있나요?"}
  C -->|있음| I["사용자 매뉴얼<br/>업무 기능 실행"]
  C -->|추가 필요| D["5.2절: 필요한 자료 선택<br/>별도 빈 DB 환경 준비"]
  D --> E["6절: 설치 준비와 계획 확인"]
  E --> F["5.3절: 필요한 개인<br/>검토 입력 준비"]
  F --> G["7절: 실제 구축"]
  G --> H["9절: 선택 범위의<br/>CQ·KG·검색 확인"]
  H --> I
```

*처음에는 작은 입력으로 처리 흐름을 확인하고, 업무용 구축은 별도 빈 DB 환경에서 진행합니다.*

E5 메일 질문 검수를 포함한다면 5.3절의 E0 수신·정규화와 검토 입력을 준비한 뒤
최초 구축을 시작합니다. 이때까지 bootstrap의 실행 상태를 만들지 않는 순서가 중요합니다.

<a id="51-공식-ts-한-개로-처음-검증한다"></a>

### 5.1 대표 자료로 소량 구축을 검증한다

**준비:** 미리보기는 Python 3.10이 준비된 저장소 루트에서 Docker 연결 전에도 실행할 수 있습니다.
실제 소량 검증 전에는 PC·소스·네트워크 준비와 [Docker 공통 완료 확인](#docker-ready)을
**설치기를 실행할 세션**에서 마칩니다. 4.3절의 별도 CLI 설정은 자동 위임을 선택한 업무에만
적용합니다. Docker 접근에 보조 그룹이 필요하고 아직 반영되지 않았다면
[2.2절의 재로그인·UID/GID 확인](#docker-group-session)을 마치고 새 세션에서 에이전트를 다시 시작합니다.
`--smoke`는 고정 TS, 회의 목록·최종 회의록·TDoc, CR·TR, 메일의 작은 대표 입력을 받아
원래 파서·적재기·로컬 BGE-M3·Neo4j·Qdrant를 연결합니다. 최초 구축과 Phase-10 회의·Phase-11 TS 갱신 경로를
같은 독립 환경에서 차례로 확인합니다. 입력과 다운로드 상한은
`scripts/common/bootstrap/config/smoke_manifest.json`에 선언합니다.
여기서 Phase-1~11은 **대표 경로의 검증 범위**이며 전체 WG·전체 CQ의 구축 완료와 구분합니다.
기존 업무 범위의 `scope.json`·`state.json`은 보존합니다. smoke를 준비하려고 삭제할 필요가 없습니다.

| 대표 입력 | 확인하는 범위 |
|---|---|
| TS 38.211 v19.5.0 한 개 | TS 구조·JSON-LD·Spec 허브·본문 청크·로컬 벡터 검색 |
| RAN1#115 회의 목록과 TDoc 한 개 | 목록 메타데이터와 본문 수신을 구분해 Phase-1 KG·Phase-6 VDB 연결 |
| 같은 회의의 최종 회의록 한 개 | 결정 추출과 Phase-2 KG |
| CR 팩 한 개, TR 38.867 v18.0.0 한 개 | CR 구조·청크, TR 메타데이터·청크·판본별 포인트 |
| RAN1 메일 메시지 한 개 | 원문 수신·정규화·메일 KG/VDB, 문서 연결의 선행 조건과 연결 지표·저장 벡터 검색 |

<a id="smoke-phase-coverage"></a>

**Phase-1~11의 대표 검증:** 아래 실행 ID를 `result.json`의 `steps`·각 로그와 대조합니다.
`phase_coverage`는 단계별 필수 실행과 근거를 모아 표시합니다. `--smoke --preview`와 `--smoke --plan`의 `PLANNED`는 준비된 실행 계획,
실행 중의 `PENDING`은 아직 완료 전 상태, `PASS`·`FAIL`은 해당 대표 경로의 실행·근거 판정입니다.
기본 프로필은 아래 모든 단계를 선택합니다. 사용자 지정 프로필에서 생략한 자료 계열은
`selected: false`, `status: NOT_SELECTED`로 표시하며, 완료 판정은 선택한 범위를 기준으로 읽습니다.

| 단계 | 대표 실행 ID | 확인하는 근거와 범위 |
|---|---|---|
| Phase-1 | `reference-jsonld`, `infra.neo4j`, `graph-ready`, `reference-identities`, `formal.p0.inputs`, `formal.p1.jsonld`, `formal.p1.load` | TS 표지의 Spec·Release와 공식 회의 목록의 회의·TDoc 메타데이터를 원래 생성기·적재기로 처리. 선택한 TDoc 본문 번호가 목록 JSON-LD에 포함되는지 확인 |
| Phase-2 | `formal.p2.parse`, `formal.p2.jsonld`, `formal.p2.load.decisions`, `formal.p2.load.roles`, `formal.p2.load.embedded` | 최종 회의록의 결정·역할·포함 요소를 파싱하고 JSON-LD·KG에 반영. 원문에서 추출한 항목 수와 회의 연결을 확인 |
| Phase-3 | `p3.parse`, `p3.jsonld`, `p3.jsonld.validate`, `p3.shacl`, `p3.load`, `graph-contract` | TS 38.211 v19.5.0 구조·절·JSON-LD·SHACL과 실제 Spec 판본→Spec 허브·Release 연결 |
| Phase-4 | `formal.p4.parse`, `formal.p4.jsonld`, `formal.p4.load` | 공식 CR 팩에서 추출한 CR 표지·본문·JSON-LD·KG. 실제 파싱 문서와 오류 여부를 확인 |
| Phase-5 | `formal.p5.parse`, `formal.p5.jsonld`, `formal.p5.load` | TR 38.867의 제목·판본·범위·문서 KG와 Release 연결. 영향 매핑은 검토 입력을 갖춘 업무 경로에서 수행 |
| Phase-6 | `formal.p6.parse`, `formal.p6.metadata`, `formal.p6.vectors`, `formal.p6.search` | 선택 TDoc 본문 파싱·KG 메타데이터·로컬 임베딩·저장 벡터 수·검색 결과의 KG 신원 연결 |
| Phase-7 | `p7-parse`, `infra.qdrant`, `p7.embed`, `p7.check.text`, `p7.check.kg`, `p7.check.relevance` | TS 본문 청크·로컬 벡터·원문·KG 연결과 고정 질의의 본문 검색 관련성 |
| Phase-8 | `formal.p8.parse`, `formal.p8.vectors`, `formal.p8.search-cache`, `formal.p8.search` | CR 본문 청크·검색 캐시·저장 벡터와 실제 검색 결과의 CR KG 신원 연결 |
| Phase-9 | `formal.p9.parse`, `formal.p9.vectors`, `formal.p9.search`, `formal.p9.releases.parse`, `formal.p9.releases.load`, `formal.p9.releases.check` | TR 본문·검색의 KG 신원 연결과 Rel-18 한 판본의 그룹·저장 payload. 여러 Release 간 품질 평가는 별도 업무 범위에서 확인 |
| Phase-10 | `updates.prepare`, `updates.p10.collect`, `updates.p10.complete`, `updates.p10.evidence` | 원래 회의 갱신 CLI의 Task 1~4·완료 이력·선택 파일의 SHA와 사후 CQ. 회의 목록·최종 회의록·TDoc 한 건의 선택 수신 범위 |
| Phase-11 | `updates.p11.ts.complete`, `updates.p11.ts.evidence` | 원래 TS 갱신 CLI의 TS-0~3: 고정 판본 수신 SHA·TS KG·본문 VDB·엔터티 동기화·완료 이력·사후 TS CQ. CR·TR 갱신과 영향 판정은 각각 필요한 선행 입력·승인을 갖춘 업무 경로에서 확인 |
| 메일 E0~E5 | `email.source`, `email.normalize`, `email.kg`, `email.vectors`, `email.anchors`, `email.health`, `email.injection` | 원문 수신·정규화·메일 KG/VDB와 연결·건전성·검색 측정. E3는 실제 결정 입력 수에 따라 대표 실행 또는 구성요소 검사, E4·E5는 `component_only`로 기록 |
| 자료 간 연결 | `formal.integration` | 모든 대표 처리와 갱신 뒤 실제 파싱 산출물의 신원·참조와 KG 노드·관계를 최종 대조 |

`phase_coverage`의 `scope`와 각 `steps[].evidence`를 함께 읽습니다. `representative`는 위 입력에 대한
처리·연결 검사이며, `component_only`는 명시된 구성요소 측정입니다. 원래 전체 CQ의 판정은
`full_cq` 등 해당 근거에 별도로 보존합니다. Phase-10·11의 CQ는 실측 항목과 `SKIP` 항목을 나누어
확인하며, 전체 업무 자료의 인수는 필요한 선행 입력을 갖춘 해당 업무 범위에서 수행합니다.
최종 `formal.integration`의 `checks`에는 실제 노드·관계 수와 대표 연결 경로를,
`sources`에는 파싱 JSON-LD·정규화 메일의 경로와 SHA를, `selected_inputs`에는 선택한 원문 메타데이터를
남깁니다. 실제 원문 수신 SHA는 앞선 수신 단계의 근거에서 확인합니다. `pending`에는 추가 원문·검토가
필요한 자료 관계와 메일 앵커를 기록합니다.

회의 목록은 목록 파일에 담긴 메타데이터를 처리하며, TDoc 본문은 지정한 한 개만 받습니다.
메일 E3의 의미 기반 연결은 기고문·결정·TS 절 컬렉션이 준비되고, 선택된 결정 입력이 1~3건일 때
원래 생성기를 실행합니다. 나머지 경우에는 실제 회의·안건 신원 대조 등 수행한 구성요소와 원래 CQ
판정을 기록합니다. E5에서는 연결 확장 수와 저장 벡터의 메일 검색을 측정합니다. 승인 에이전트의
자연어 질문·답변·보고서는 사용자 매뉴얼에서 이어갑니다.

**서버를 선택한 경우** 다음은 운영자와 디스크 사용 증가량 20 GB, 남겨 둘 디스크 5 GB와
가용 메모리 2.5 GB를 정한 경우의 미리보기 예시입니다. 실제 할당량에 맞춰 바꾸세요.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target server --profile cpu --smoke --preview \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

서버에서는 이 명령에서 `--preview`를 `--plan`으로 바꿔 준비하고, 준비 결과를 확인한 뒤
`--plan`만 빼고 실행합니다. 각 단계에서 아래와 같은 방법으로 결과를 확인합니다.

**개인 PC에서 실행하는 경우** 첫 소량 검증에도 [실행 한도](#resource-limits)를 정해 세 명령에 동일하게 전달합니다.
아래 값은 예시이며, 자신의 작업에 허용할 디스크 증가량과 남길 디스크·메모리 여유로 바꿉니다.
실제 사용량은 실행 결과에서 확인합니다.
아래 명령은 **하나씩 실행하고 종료 코드·출력을 확인한 뒤** 다음 명령으로 진행합니다.
첫 명령의 판독 기준은 [미리보기 결과 확인](#preview-results)을 따릅니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --profile cpu --smoke --preview \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

미리보기의 범위와 자원 기준을 확인한 뒤 환경을 준비합니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --profile cpu --smoke --plan \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

준비 명령이 정상 종료되고 실행 환경을 확인했으면 마지막에 출력된 `다음 설치 명령`을 사용합니다.
같은 옵션으로 직접 실행할 때는 아래 명령을 사용합니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --profile cpu --smoke \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

세 명령 모두 [3.3절의 배포 파일 검사](#release-source-check)를 자동으로 수행합니다.
첫 명령은 쓰기 없이 소스·대표 입력·자원을 확인합니다. 둘째 명령은 소스 검사에 통과한 후
Python 가상환경(venv)·패키지·`.env`를 준비하고 고정 입력 계획을 보여 줍니다. 계획 JSON의
`writes: 0`과 `network: 0`은 고정 입력 계획을 생성하는 단계의 집계입니다.
빈 캐시에서 시작하는 최초 설치 검증의 준비 조건과 기록 항목은
[배포 점검 안내 작업 3](internal_deployment_readiness.md#새-가상환경의-설치통합-검증)을 따릅니다.
셋째 명령은 CPU 프로필로 검증합니다. GPU가 준비되어 있으면 세 명령 모두 `--profile gpu`로 바꿉니다.
CPU 경로는 GPU 냉각용 배치 휴지시간을 생략하고, GPU 경로는 기존 대기 비율을 유지합니다.
원문 수신이 끝난 뒤에도 로컬 임베딩 연산에는 시간이 걸립니다. CPU 성능에 따라 소요 시간이
달라지므로, 현재 단계와 같은 실행 폴더의 단계별 로그를 확인하세요. Phase-7은 모델 초기화·
임베딩·휴식·업로드 시간을 나누어 기록하고, 실제 처리한 본문 문자량과 시간으로 현재 선택
입력의 남은 임베딩 시간을 대략 표시합니다. 모델 초기화·다른 단계·업로드를 포함한 전체
완료 시각의 예측은 아닙니다. 관측 전이나 배치 실패 뒤에는 ETA를 확정하지 않습니다.
실제 smoke 실행은 패키지·모델 준비 전에 현재 세션의 Docker 접근을 확인합니다.
권한 오류가 나오면 `id -nG`와 2.2절의 재로그인 절차를 먼저 확인하세요. daemon이 꺼졌거나
다른 context를 선택한 경우에는 해당 안내에 따라 연결을 복구합니다. 이 사전 확인은 `--plan`에서는
수행하지 않으므로, plan 성공과 실제 Docker 접근 가능 여부는 따로 확인합니다.
실행 시에는 패키지를 준비한 뒤, 모델 수신과 DB 기동 전에 대표 회의 폴더 목록을 확인합니다.
`--preview`와 `--plan`은 이 목록 요청을 보내지 않습니다. 목록 점검에서 멈추면
[10절](#10-문제를-만났을-때)의 상태별 대응을 따릅니다.
TS ZIP 약 1.25MB와 나머지 정규 자료 약 2.85MB, 지정한 메일의 두 응답만 받습니다.
패키지·고정 모델과 Docker 이미지의 최초 수신량은 2절의 별도 항목을 확인합니다.
다운로드는 명시한 파일·메시지에 한정합니다. WG 전체 목록 순회와 전체 회의 본문 수집은
업무용 구축에서 별도로 선택합니다.

Neo4j·Qdrant의 포트와 고정 컨테이너·볼륨 이름이 비어 있는 새 환경을 사용합니다.
검증 후에는 같은 DB를 임의 삭제하지 말고 결과 확인과 필요한 기능 작업에 사용합니다.
`--scope`·`--allow-open`·`--retry-step`은 실제 범위 구축용이므로 `--smoke`와 함께 쓰지 않습니다.

**진행 및 결과 확인:** 실행 중에는 설치기를 시작한 터미널에서 단계를 확인합니다.
종료 후 검증 결과는 `logs/common/bootstrap/smoke-<UTC시각>/result.json`에서 확인합니다.
가상환경·패키지·대표 회의 목록 점검·모델 준비 중에 실패하면 이 파일이 아직 생성되지 않을 수 있습니다.
이 경우에는 터미널에 표시된 준비 단계의 오류를 먼저 확인합니다.
그 JSON의 `status`, 고정 입력의 URL·SHA, `steps`의 실제 종료 코드와 `original_gates`·
`bounded_gates`를 확인합니다. `original_gates`에는 원래 JSON-LD·본문·KG 연결 검사가,
`bounded_gates`에는 JSON-LD 값·Spec 허브 연결을 확인하는 `p3.shacl`, 적재된 연결을
조회하는 `graph-contract`, 검색 관련성 검사 `p7.check.relevance`가 기록됩니다.
smoke는 받은 TS 표지의 규격·Release를 Phase-1의 실제 reference 생성 함수로 처리하여
`specs.jsonld`·`releases.jsonld`를 만들고, 운영 적재 함수를 함께 사용합니다.
이어서 실제 회의 목록의 Phase-1 생성·적재와 해당 TDoc 본문을 별도로 처리합니다.
`phase_coverage`와 각 `steps[].evidence`에서 실행 단계, 입력 건수, 원본 함수·CLI,
`component_only` 등 검사 범위와 원래 `full_cq` 결과를 함께 읽으세요. `component_only`는 해당 처리와 측정을
수행했다는 뜻이며, 원래 전체 범위의 CQ 완료를 뜻하지 않습니다.

`p3.shacl`은 DB 기동·적재 전에 문서 안의 값·필수 속성·참조 표현을 검사하고, 실제 Phase-1
산출물과 Phase-3 Spec 변형 사이의 클래스·역할 구분·규격 번호·Release를 원본 두 SHACL
shape로 대조합니다. 적재 후 `graph-contract`는 실제 DB의 허브·Release 식별자와 연결을
조회합니다. 적용된 shape와 건수는
`source/logs/tsg/RAN/formal/RAN1/phase-3/shacl-local-values.json`의
`connected_spec_hubs`에서 확인합니다. 다른 클래스의 교차파일 제약은 전체 RDF 감사에서
확인하며, `deferred_constraints`와 `full_shacl_conformance: false`로 구분합니다.
완료 여부는 `result.json`의 최상위 `status`로 판단합니다. 개별 Phase가 모두 `PASS`여도
마지막 자료 간 연결 검사(`formal.integration`)가 실패하면 전체 결과는 `FAIL`입니다.
실패한 단계의 `.log`는 같은 실행 폴더에 있습니다. 메일·규격 갱신의 전체 CQ 여부는
각 단계의 증거와 `pending_scope`로 따로 확인합니다.

**검색 관련성 확인:** 고정 질의 `Physical resource blocks and resource element mapping`의
상위 5개 본문 결과를 TS 38.211 v19.5.0의 §4.4.3(Resource elements)·
§4.4.4(Resource blocks)와 대조합니다. 각 절의 하위 절도 정답 범위에 포함하며,
예상 절 두 계열 중 하나 이상을 찾으면 검색 재현율 0.5 이상으로 통과합니다. 참조 문장만 있는
결과나 빈 결과는 이 검사를 통과하지 않습니다. 결과·판정·라벨 출처는 같은 실행 폴더의
`p7.check.relevance.log`에 기록합니다. 기본 검색이 참조 문장을 구분하는 방법과 이를
명시적으로 조회하는 옵션은 [청킹·검색 기준](../../tsg/build/standards/chunking_standards.md#35-원문-자체가-짧거나-다른-절만-참조하는-경우)을
참고하세요. 이 검사는 한 질의의 확인이며, 업무용 전체 검색 평가는 선택 WG의 CQ로 진행합니다.

| 소량 검증 결과 | 위치 |
|---|---|
| 전체 결과·실행 시간·단계 종료 코드·로그 SHA | `logs/common/bootstrap/smoke-<UTC시각>/result.json` |
| 원문·파싱·JSON-LD·청크 | 같은 실행 폴더의 `source/data/`, `source/ontology/`, `source/vectordb/` |
| 검증 Neo4j 계정·비밀번호 | 같은 실행 폴더의 `source/.env` (`NEO4J_USER`·`NEO4J_PASSWORD`) |
| 단계별 진단 | 같은 실행 폴더의 `<단계>.log` |
| 소량 CR 검색 캐시·입력 해시·생성 기록 | 같은 실행 폴더의 `source/logs/common/bootstrap/formal/cr-search/` |
| 그래프·벡터 DB | 이 검증을 위해 처음 만든 Docker 컨테이너와 이름 있는 영구 저장소(named volume) |

**검증 DB의 자격증명:** smoke는 실행마다 비밀번호를 새로 생성해 `<실행폴더>/source/.env`에
저장하고 그 값으로 Neo4j를 기동합니다. 같은 파일의 `NEO4J_URI`에는 이번 검증의 RAN1 주소를
저장합니다. 계정은 `neo4j`입니다. 설치한 배포본의 저장소 루트
`.env`는 별도 파일이므로, 그 비밀번호로 검증 DB에 접속하면 인증이 실패할 수 있습니다.
검증 DB에 수동 접속할 때도 해당 실행의 `source/.env`를 사용하고, 비밀번호를 채팅·로그에
붙이거나 두 `.env`를 서로 덮어쓰지 않습니다.

**소량 검증을 통과했다면** 현재 대화에 [질문 한 건](internal_user_manual.md#first-question)을 보내세요.
에이전트가 이번 실행의 `result.json`에서 `status: PASS`를 확인하고 기존 자료를 조회합니다.
`next_action`에는 첫 질문과 자료 선택을 위한 [다음 단계](internal_agent_workflow.md#after-smoke)가 있습니다.
아래는 에이전트가 사용하거나 직접 실행할 때 참고할 절차입니다.

**기능 연습으로 이동:** 질문·기능 명령은 `result.json`의 `source_only_work_root`에서 실행합니다.
이 폴더에는 위 검증 DB의 `.env`와 실제 소량 범위 설정이 있습니다. 설치한 배포본 루트에서 아래
명령을 실행합니다. 방금 설치기를 실행한 명령의 마지막 JSON에서 `source_only_work_root`를
읽고 그 폴더의 상위에 있는 `result.json` 절대 경로를 입력합니다.

```bash
(
set -euo pipefail
SPECTRA_RELEASE_ROOT="$PWD"
PY="$SPECTRA_RELEASE_ROOT/scripts/common/bootstrap/.venv-cpu/bin/python" # GPU 프로필은 scripts/common/bootstrap/.venv/bin/python
SMOKE_RESULT='' # 방금 실행의 source_only_work_root 상위에 있는 result.json 절대 경로
: "${SMOKE_RESULT:?이번 실행의 결과 파일을 지정하세요}"
SMOKE_COMMAND=(-c '"$PY" -B scripts/common/bootstrap/prepare_agent_task.py --help')
SMOKE_WORK_ROOT="$("$PY" -B - "$SMOKE_RESULT" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text())
if data.get('status') != 'PASS':
    raise SystemExit('소량 검증 PASS 결과를 확인한 뒤 기능 연습으로 이동하세요')
root = Path(data['source_only_work_root'])
if not root.is_absolute() or not root.is_dir():
    raise SystemExit('검증 실행용 코드 폴더의 절대 경로를 확인하세요')
print(root)
PY
)"
cd "$SMOKE_WORK_ROOT"
env -u NEO4J_USER -u NEO4J_PASSWORD \
  -u NEO4J_URI -u NEO4J_BOLT -u NEO4J_PORT_BASE \
  -u QDRANT_URL -u SPECTRA_EMBEDDING_CONFIG PY="$PY" bash --noprofile --norc "${SMOKE_COMMAND[@]}"
)
```

이 예제는 결과 파일·PASS 상태·작업 경로를 확인한 뒤 해당 폴더에서 작업팩 명령의 도움말을
출력합니다. 검증 실행용 코드 폴더의 DB·임베딩 설정을 사용하고, 설치 가상환경의 절대 경로
`PY`와 회사 CA·프록시 설정은 이어받습니다.

- 에이전트가 일회성 터미널 도구로 실행할 때는 `-c` 뒤에 실제 업무 명령을 넣고 같은 도구 호출에서
  위 블록을 실행합니다. 호출할 때마다 배포본 루트에서 시작합니다.
- 사용자 터미널에서 명령을 여러 번 입력하려면 `SMOKE_COMMAND=()`로 바꿔 하위 셸을 엽니다.
  사용자 매뉴얼의 명령을 그 안에서 실행하고, 연습을 마치면 `exit`로 나옵니다.

**검증 자원 정리:** 원문·로그·실행용 코드 폴더와 DB는 결과 확인과 기능 사용을 마칠 때까지 보존합니다.
검증 전용 환경을 폐기할 때는 결과·입력 SHA와 필요한 최소 기록을 보존하고, 사용을 마친
**해당 검증의 실행 폴더와 직접 만든 컨테이너·볼륨만** 정리합니다. 공유 이미지와 다른 DB는 유지합니다.
`result.json`의 `namespace.daemon_id`와 `created_services`의 컨테이너 ID·연결된 볼륨을 현재
Docker에서 조회한 정보와 대조합니다. 이후 단계가 실패해도 확인한 컨테이너 ID는 기록에 남습니다.
연결된 볼륨은 목록에서 확인하고, 삭제하기 전에 소유를 별도로 확인합니다. 컨테이너 기동 전에 생성된
볼륨은 기록에 없을 수 있습니다. 소유를 확인할 수 없는 자원은 운영자가 확인할 때까지 그대로 둡니다.
다시 실행할 때는 새 PC/독립 Docker namespace를 사용하거나, 운영자가 이전 검증의 소유 DB만
명시적으로 정리한 뒤 새 실행 폴더에서 시작합니다. 자동 삭제·재개 옵션은 제공하지 않습니다.
추가 업무 자료가 필요하면 다음 절에서 범위를 선택하고 별도 빈 DB 환경에서 구축합니다.
회의 업무는 [TDoc 본문 선택](#bounded-tdocs) 또는 [최종 회의록의 결정 선택](#bounded-reports)으로
이어갑니다. 선택한 세 배열을 6절의 준비와 7절의 실제 구축에 유지하며, 완료한 TDoc 환경의 다음
회의는 [제한 TDoc 추가 절차](internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기)로 계획합니다.

### 5.2 실제 업무용 구축 범위를 선택한다

**관심 WG와 실제 다운로드 범위를 따로 정합니다.** 먼저 첫 질문·결과 한 건과 필요한 자료 유형,
규격 번호·정확한 Release 또는 회의 폴더·기간, 실제 할당량과 허용할 RAM·디스크 증가량·시간을 확인합니다.
현재 자료로 가능한지 살펴보고, 추가 구축은 아래의 지원되는 작은 업무 범위부터 선택합니다.
개인 PC는 작은 범위와 순차 실행부터, 서버는 운영자가 확인한 할당 자원·기존 서비스·독립 환경에서
시작합니다. 공통 질문과 두 경로의 선택 기준은 [시작 안내](internal_agent_workflow.md#installation-target)를 따릅니다.

고정 입력의 `--smoke`로 여러 처리 경로의 연결을 확인한 뒤, 업무 자료는 종류별로 선택합니다.
RAN1~5에서 **TS/TR은 규격·Release**, **TDoc와 최종 회의록은 회의 번호 범위·정확한 폴더**,
**CR은 공식 팩 URL·Release**, **이메일은 정확한 메시지 ID**로 선택합니다. TS/TR은 한 실행에
함께 선택할 수 있고, TDoc·회의록·CR·이메일은 종류별로 새 소스·빈 DB 환경에 각각 구축합니다.
각 경로는 원래 파서와 적재기를 사용하며, 받은 자료의 신원·본문·KG·벡터를 선택 범위 검사로
대조합니다. 전체 WG의 authored CQ와 다른 범위의 검사입니다.
WG 전체 구축은 범위와 자원 소요를 검토하고 사용자가 선택할 때 아래 `full` 경로를 사용합니다.

**범위를 바꾸려면** 실행 전에 `--preview`로 후보를 비교하세요. 실행기가 `state.json`에 실행 조건이나
단계를 기록한 뒤에는 다른 범위의 미리보기도 거절합니다. 다른 범위는 새 코드 사본에서 준비하고
기존 `scope.json`과 `state.json`은 재개할 때까지 보존하세요.

<a id="bounded-examples"></a>

#### 목적별 예시와 공통 준비

다음 표에서 목적에 맞는 예시 **한 가지**를 고릅니다. 표의 규격·회의·메시지는 선택 문법을
설명하는 예시이며, 실제 업무에 필요한 자료로 바꿉니다. 원문 제공 여부는 공식 목록 조회·수신
단계에서 확인합니다. 처음 연결만 확인하려면 5.1절의 고정 대표 입력을 사용합니다.

| 처음 하려는 일 | 시작 범위 예시 | 실행 예시 |
|---|---|---|
| 규격 질의응답 | TS 38.214, Release 18 한 규격 | [TS·TR 선택](#bounded-specs) |
| TR 분석 | TR 38.743, Release 19 한 규격 | [TS·TR 선택](#bounded-specs) |
| 회의 기고문 분석 | RAN1의 `TSGR1_121` 폴더 한 개 | [TDoc 선택](#bounded-tdocs). 한 회의도 수천 건일 수 있음 |
| 회의 결정 확인 | RAN1의 `TSGR1_115` 최종 회의록 | [회의록 선택](#bounded-reports). 목록 메타데이터와 결정 구축 |
| CR 본문 분석 | 공식 CR 팩 한 개의 지정 WG·Release | [CR 선택](#bounded-cr). 팩 안의 문서 수 확인 |
| 이메일 분석 | 정확한 메시지 ID 한 개 | [메일 선택](#bounded-email). 추가 문맥은 다음 범위로 선택 |

**실행 위치:** Ubuntu 또는 Linux의 Bash에서 업무용으로 받은 소스의 저장소 루트로 이동합니다.
`pwd`로 경로를 확인하고 `test -f scripts/common/bootstrap/install.sh`의 종료 코드가 0인지
확인합니다. 예시마다 새 터미널을 열었다면 아래 공통 배열도 다시 설정합니다.

```bash
PROFILE_ARGS=(--profile cpu) # GPU 환경은 --profile gpu
RESOURCE_ARGS=(--target pc --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5)
```

위 배열은 개인 PC 예시입니다. **서버에서는** `RESOURCE_ARGS`의 `--target pc`를 `--target server`로
바꾸고 `PROFILE_ARGS`의 프로필과 [서버 필수 한도](#installation-target)를 지정하세요.
자원 값은 예시입니다. 디스크 여유 5 GB와 가용 메모리 2.5 GB를 남기고, 사용 증가량 20 GB를
중단 기준으로 지정합니다. 필요한 총용량이나 RAM 사용 상한을 보장하는 값은 아니므로 현재 할당량과
사용자가 허용한 예산으로 바꿉니다. 자세한 의미는 [실행 한도](#resource-limits)를 따릅니다.
이후 예시의 `SCOPE_ARGS` 한 가지를 정하고 같은 세 배열로 미리보기·6절 준비·7절 실행을 진행합니다.

<a id="preview-results"></a>

#### 미리보기 결과를 확인하고 다음 단계로 간다

명령이 끝나면 **바로 다음 명령으로 `echo "$?"`를 실행**하거나, 에이전트 실행 도구가 반환한
해당 명령의 종료 코드를 확인합니다. 미리보기의 짧은 JSON 전체를 읽고 다음 항목을 대조합니다.

| 확인 항목 | 기대 결과와 다음 행동 |
|---|---|
| 종료 코드와 실행 범위 | 종료 코드 `0`, `execute: false`, `writes: 0`, `network: 0`인지 확인 |
| 실행 위치와 프로필 | `target`이 지정한 `pc` 또는 `server`와 일치(생략 시 `null`). `profile`이 선택한 `cpu` 또는 `gpu`와 일치 |
| 제한 업무 구축 | `selection.mode`가 `bounded`이고 `selection.selection`의 자료·규격·Release가 선택과 일치 |
| 회의와 건수 | `selection.meetings.<WG>.folders`와 `selection.counts` 대조. 규격 한 개는 `spec_release_pairs: 1`, 메일 한 개는 `email_messages: 1` |
| 고정 소량 검증 | `selection.mode: smoke` 확인. 이 경로는 업무용 규격·회의 선택과 별도 |
| 자원 상태 | `disk`·`memory_reserve_state`·`maximum_growth`와 `next` 확인. 종료 코드가 `0`이 아니거나 자원 차단이면 원인을 해결하고 같은 미리보기로 다시 확인 |

`estimate`의 미측정 수치는 `null`입니다. `--max-new-gb`를 지정하고 사용 증가량을 계산할
기준값이 아직 없으면 `maximum_growth.state`는 `unknown`입니다. 종료 코드 0이어도 필요한
총용량은 별도로 확인합니다. 선택 범위와 자원 기준을 확인한 뒤
같은 옵션에서 `--preview`를 빼고 `--plan`으로 준비합니다. 입력 오류가 나면 10절의 해당 행을
따르며, 필수 옵션을 삭제하거나 `full`로 바꿔 통과시키지 않습니다.

<a id="bounded-tdocs"></a>

#### 회의·TDoc부터 시작하는 작은 업무 구축

아래 명령을 복사하기 전에 [공통 준비](#bounded-examples)의 `PROFILE_ARGS`·`RESOURCE_ARGS`를 같은 Bash 세션에 설정합니다.

회의 한두 개의 기고문으로 검색·분석을 시작하려면 `--data-kind tdoc`를 선택합니다.
**업무용 TDoc의 최소 선택 단위는 회의 폴더**이며, 해당 폴더의 공식 수집 목록에 포함된
기고문 본문을 모두 받습니다. 한 회의도 수천 건이 될 수 있으며, smoke의 TDoc 한 건 검증과
구분합니다. 회사·안건·주제 조건은 구축 후 조회에 사용합니다. 결정만 필요한 업무는 뒤의
`--data-kind meetings` 경로를 검토합니다. 다음 예시는 RAN1의 #121에 해당하는 폴더를 선택합니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --data-kind tdoc --min-company-tdocs 1
  --meeting RAN1:TSGR1_121)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

번호 범위는 `--scope RAN1:120-121`처럼 지정합니다. 양 끝 번호를 모두 포함하며 같은 번호의
bis·전자회의 폴더도 함께 선택합니다. 예를 들어 현재 목록에서 이 범위에는 `TSGR1_120`,
`TSGR1_120b`, `TSGR1_121`이 포함됩니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1:120-121 --data-kind tdoc --min-company-tdocs 1)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

두 본회의 폴더만 고르는 예시는 다음과 같습니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --data-kind tdoc --min-company-tdocs 1
  --meeting RAN1:TSGR1_120 --meeting RAN1:TSGR1_121)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

RAN2~5도 같은 문법을 사용합니다. 실제 폴더명은 [배포본의 회의 목록](#meeting-folders)에서 확인하고,
필요한 경우 `--exclude-meeting WG:폴더`를 함께 사용합니다. **번호 양 끝이 없는 WG만 지정하거나
회의 선택을 생략하면 제한 TDoc 구축을 시작하지 않습니다.** 미리보기에서 선택된 폴더를 확인한 뒤
같은 배열로 6절의 `--plan`과 7절의 실행을 진행합니다. 한 회의에도 많은 기고문이 있으므로
폴더 수와 다운로드 건수·용량을 구분하고 아래의 디스크·메모리 한도를 함께 정합니다.

본회의와 bis는 별도 회의로 처리합니다. `TSGR1_100`과 `TSGR1_100_e`처럼 같은 정규 회의를
가리키는 대체 폴더가 겹치면 미리보기에서 해당 이름을 알리고 중단합니다. 이때는 실제 사용할
폴더 하나를 `--meeting`으로 고릅니다. 취소된 회의처럼 처리 대상이 아닌 폴더가 포함되면
`--exclude-meeting`으로 제외한 뒤 실제 선택 목록을 다시 확인합니다.

개인 PC와 서버 모두 첫 TDoc 구축은 아래 명령으로 준비하세요. 6절의 일반 계획 명령을 대체합니다.
계획을 검토한 뒤 출력된 `다음 설치 명령`을 실행하면 모델을 준비하고 환경을 점검한 다음,
선택한 회의의 다운로드 목록을 만들고 멈춥니다. 이때는 기고문 원문을 받지 않습니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" \
  "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --until bounded.meetings.urls --plan
```

목록 생성이 중단되면 [8절 재시도 예시](#retry-work-build)처럼 `--until bounded.meetings.urls`를
유지합니다. 목록 생성이 끝나면 대상 건수와 자원 한도를 확인합니다. 원문을 받기로 정한 뒤에만
출력된 실행 명령에서 `--until bounded.meetings.urls`를 빼고 같은 프로필·범위·자원 한도로 이어갑니다.
다운로드는 한 파일씩 처리합니다.
범위를 다시 줄여야 하면 실행을 멈추고 새 작업 사본에서 계획하며,
이미 시작한 `scope.json`이나 `state.json`을 수정해 범위를 바꾸지 않습니다.

이 경로는 선택한 회의의 TDoc 목록·원문을 받아 Phase-1의 회의·기고문 그래프와 Phase-6의
본문·벡터를 구축하고 원문·KG·VDB의 대응을 검사합니다. 저장된 모든 벡터의 차원·거리 설정·
유한값·단위 길이를 확인하고, TDoc마다 대표 청크 한 개를 같은 인코더로 다시 계산해 대조합니다.
벡터는 최대 256개씩 읽으며, 대표 본문의 재인코딩 시간은 문서 수에 따라 늘어납니다.
이 검사는 본문과 저장 벡터의 대응을 확인합니다. 업무 질문의 검색 관련성은 실제 질문과
정답 근거를 함께 정해 확인하세요. 전체 WG의 TS·TR·CR·메일과
회의 결정 그래프는 별도 자료입니다. 기고문에서 다른 회의나 규격을 참조해도 자동으로 범위를
넓히지 않으며, 해당 원문이 필요한 업무는 추가 자료 계획을 세웁니다. Company 생성 최소 기고 수는
위 예시의 `--min-company-tdocs 1`처럼 최초 준비 시 정하고 이후 같은 기준을 유지합니다.

처음에는 새 소스 사본과 빈 DB에서 시작합니다. 완료 후 회의를 추가할 때는
[갱신 안내의 제한 TDoc 추가 절차](internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기)를 사용하며 초기 `scope.json`과
`state.json`을 직접 바꾸지 않습니다.

<a id="bounded-specs"></a>

#### 규격·Release를 지정한 작은 업무 구축

RAN1~5의 TS/TR 규격으로 질의응답을 시작하려면 **제한 구축**을 선택합니다.
고정 대표 입력의 `--smoke`와 달리 사용자가 WG·자료 종류·규격 번호·Release를 정합니다.
여러 WG의 TS·TR을 함께 고를 수 있으며 **WG·자료 종류·규격마다 Release 한 개**를 선택합니다.
같은 WG의 서로 다른 규격에도 각각 다른 Release를 지정할 수 있습니다.

**TS 한 규격:** 같은 자료 종류와 Release로 규격을 고를 때는 다음 선택 문법을 사용합니다.
규격 번호는 `38.214`처럼 소수점 뒤까지 씁니다. `38`은 이 옵션에 사용할 규격 번호가 아닙니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --data-kind TS --spec RAN1:38.214 --release 18)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

`--spec RAN1:38.211`처럼 규격을 추가하면 지정한 Release를 함께 사용합니다.
**TR 한 규격:** `--data-kind TR`과 해당 WG의 TR 규격 번호로 선택합니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN3 --data-kind TR --spec RAN3:38.743 --release 19)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

규격마다 다른 Release를 정하거나 TS·TR을 함께 고를 때는 다음처럼 `--document`를 반복합니다.
각 자료의 형식은 **`WG:종류:규격:Release`**이며 선택한 각 WG도 `--scope`로 명시합니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --scope RAN3
  --document RAN1:TS:38.211:18
  --document RAN1:TS:38.214:19
  --document RAN3:TR:38.743:19)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

이 예시는 자료별 선택 문법입니다. RAN1의 두 TS에 Release 18·19를 각각 지정하고 RAN3의 TR을
함께 선택하며, 자료별 대응은 명시한 세 조합으로 유지됩니다. `--data-kind`를 생략하면 TS·TR을 추론하며,
명시하면 그 목록과 일치해야 합니다. `--document`는 `--spec`·`--release`와 함께 사용하지 않습니다.
동일한 WG·자료 종류·규격을 서로 다른 Release로 중복 선택하지 않습니다. 회의 번호나 폴더로
TS/TR 범위를 정하지 않으며, 회의 TDoc는 앞 절의 별도 실행으로 선택합니다.

미리보기부터 6절의 `--plan`과 7절의 실제 실행까지 같은 선택 옵션을 유지합니다. 같은 규격과 판본도
`--document`와 `--spec`으로 각각 지정하면 서로 다른 구축 범위로 저장됩니다.
요청한 판본의 제공 여부는 공식 archive 조회·다운로드 단계에서 확인합니다. Release 안에서는
공식 목록의 최신 판본을 선택하고 원문·본문 SHA를 기록합니다. 선택한 원문만 수집하여 파싱·참조
허브·SHACL·KG·VDB·원문 연결과 범위별 검색 검사를 수행하며, 전체 WG의 기존 CQ 완료와 구분합니다.
벡터 검사는 저장된 전체 점의 차원·Cosine 거리 설정·유한값·단위 길이를 확인하고,
규격·Release별 본문 한 건을 같은 인코더로 다시 계산해 저장 벡터와 대조합니다. 모델 판본·
입력 SHA·코사인 유사도는 표본 기록에 남깁니다. 이 검사는 인코딩·저장의 일치를 확인하며,
자신의 업무 질문에 맞는 검색 관련성은 실제 질문과 정답 근거로 별도 확인합니다.
선택 TR은 검증한 원문에서 제목·Release 등의 문서 KG와 본문 VDB를 구축합니다. 본문 청크에는
기존 WG 파서가 읽는 절 텍스트·표 셀 텍스트·표와 그림의 캡션·수식의 선형 텍스트를 담습니다.
그림 내용과 수식의 정확한 표기는 원문의 이미지·수식과 대조합니다. 영향·WorkItem·결정 판정은
전체 구축의 별도 근거·승인 경로를 따릅니다. 원문 변환·KG·VDB까지 나누어 실행하려면
[부분 실행 안내](#부분-실행과-계획-조회를-구분한다)의 자료별 `--until` 단계를 고릅니다.

새 소스 폴더와 비어 있는 DB 환경이 필요합니다. `scope.json`의 `namespace`는 선택별
파일·실행 기록의 구분자이며 DB 포트나 컬렉션을 분리하는 기능은 아닙니다. 기존 선택 WG의 DB와
같은 daemon에서 동시에 별개 구축을 시작하지 않습니다. 여러 WG를 선택해도 WG별 Neo4j와
공용 Qdrant 한 개를 사용하며 무거운 적재·임베딩은 순차 실행합니다. 제한 TS/TR 구축은 초기
SHA 계약을 유지하며, 기존 Phase-10/11의 `--task`·`--dry-run`도 사전 검사에서 거절합니다.
현재 판본을 조회하거나 새 규격·Release를 새 소스·데이터와 독립 DB 환경에 구축합니다.
전체 업무 구축의 기존 Phase-10/11 갱신 절차는 [갱신 안내](internal_update_guide.md)를 따릅니다.

#### 최종 회의록·CR·이메일을 각각 구축하기

다음 세 예시 중 한 가지를 `SCOPE_ARGS`로 정하고, 각 예시의 `--preview`, 6절의 `--plan`,
7절의 실제 실행 순서로 진행합니다. 종류를 바꿀 때는 새 소스와 비어 있는 DB 환경을 사용합니다.
전체 WG의 TDoc·TS·TR·메일 수집을 함께 실행하지 않습니다.

| 자료 | 명시할 입력 | 구축하는 내용과 확인 범위 |
|---|---|---|
| 최종 회의록 | `--data-kind meetings`와 회의 범위 또는 정확한 폴더 | 공식 TDoc 목록의 문서·회의·안건 메타데이터, 최종 회의록의 결정과 결정 본문 벡터. 기고문 본문 전체는 수집하지 않음 |
| CR | `--cr-pack WG:Release:공식ZIP_URL` | 선택 팩에서 해당 WG·Release의 실제 CR 표지·본문과 문서 벡터. TS 절 수정 관계·WorkItem·최종 판정은 해당 입력을 갖춘 전체 구축에서 확인 |
| 이메일 | `--mail-message WG:archive_code:msg_id` | 지정 메시지의 원문·스레드 메타데이터·발신자와 본문 벡터. TDoc 연결이 없는 독립 메일 그래프로 시작하며 전체 스레드나 교차 문서 관계의 검증과 구분 |

<a id="bounded-reports"></a>

아래 명령을 복사하기 전에 [공통 준비](#bounded-examples)의 `PROFILE_ARGS`·`RESOURCE_ARGS`를 같은 Bash 세션에 설정합니다.

**최종 회의록:** 실제 폴더 이름을 미리보기에서 확인합니다. 다음 예시는 한 회의입니다.
숫자 범위 `--scope RAN1:120-121`도 사용할 수 있습니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --data-kind meetings
  --meeting RAN1:TSGR1_115)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

회의록 경로는 공식 목록과 최종·승인 회의록으로 식별되는 원문을 받습니다. 파일명과 목록만으로
회의록을 식별할 수 없으면 해당 회의에서 멈춥니다. 일반 기고문 ZIP을 무작위로 받아 채우지 않습니다.

<a id="bounded-cr"></a>

**CR:** 공식 TSG_RAN 회의의 `Docs/RP-번호.zip` 주소를 복사하고 처리할 WG와 Release를 함께
지정합니다. 아래는 입력 형식 예시이며, 실제 팩의 WG·Release와 원하는 CR을 먼저 확인합니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1
  --cr-pack RAN1:18:https://www.3gpp.org/ftp/tsg_ran/TSG_RAN/TSGR_102/Docs/RP-233707.zip)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

여러 팩은 `--cr-pack`을 반복합니다. 선택한 WG·Release의 CR이 실제 표지에 있어야 하며, 일치하는
문서가 없으면 파싱 단계에서 멈춥니다. 작은 구축의 상한은 WG별 원문 64 MiB·해제된 파일 합계
256 MiB·항목 10,000개입니다. 더 큰 팩이나 지원하지 않는 압축 형식은 범위를 다시 정합니다.

<a id="bounded-email"></a>

**이메일:** 공식 ETSI 아카이브의 A2 메시지 링크에서 `archive_code`와 `msg_id`를 확인합니다.
예를 들어 A2 값 `3GPP_TSG_RAN_WG1;88b80529.2311C`는 `RAN1:2311C:88b80529.2311C`입니다.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1
  --mail-message RAN1:2311C:88b80529.2311C)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

`--mail-message`는 한 실행에 최대 32개까지 반복합니다. 상세 HTML은 메시지당 2 MiB, 본문은
8 MiB, WG별 응답 합계는 32 MiB까지 받습니다. 이 경로는 메시지 ID를 고정하며 날짜 범위나
아카이브 전체를 대신 선택하지 않습니다. 부분 스레드의 앞뒤 맥락은 선택한 메시지 안에서
확인하고, 추가 메시지가 필요하면 정확한 ID를 더한 새 범위로 구축합니다.
이 경로는 메시지 본문과 메타데이터를 수신하며, 첨부 파일은 필요한 경우 공식 원문의 링크를 확인해 별도로 준비합니다.

CR·회의록·이메일의 추가 자료는 새 소스·데이터와 독립 DB 환경에서 구축합니다. 완료한 TDoc의
회의 추가와 전체 업무 구축의 Phase-10/11 갱신은 [갱신 안내](internal_update_guide.md)를 따릅니다.

<a id="resource-limits"></a>

#### 설치 전 조회와 실행 한도

`--preview`는 Python 표준 라이브러리만 사용하며 설치·파일 쓰기·네트워크 호출을 수행하지
않습니다. 선택 조건과 현재 읽을 수 있는 자원을 표시합니다. `--plan`은 환경을 설치한 뒤 실제
단계 계획을 확인하는 별도 명령입니다. 미리보기의 WG 수·회의 폴더 수·규격과 Release 조합 수는
로컬 목록과 선택값에서 계산합니다. 원격 파일 수(`source_file_count`), 다운로드 바이트
(`source_download_bytes`), 최대 디스크 사용량(`total_peak_bytes`), 최대 메모리 사용량(`peak_memory_bytes`),
처리 시간(`processing_seconds`)은
미리보기에서 측정하지 않으므로 `estimate`에 `null`로 표시합니다.

공통 준비에서 정한 `--min-free-gb`는 확인한 각 파일시스템에 남길 디스크 여유,
`--max-new-gb`는 실행 시작 이후 확인한 파일시스템들의 사용 증가량 합계,
`--min-memory-gb`는 가용 메모리의 중단 기준입니다. GB는 10억
바이트입니다. 실제 준비·실행에도 **같은 옵션을 계속 전달**합니다. 한도는 필요 용량 예측이
아니며, 같은 파일시스템에서 다른 프로그램이 쓴 공간도 증가량에 포함됩니다. 설치기는 기본적으로
가용 메모리 2 GiB를 실행 여유 기준으로 검사합니다. 실행 전과 실행 중 약 1초 간격으로 확인하며,
부족이 관측되면 자신이 시작한 자식 작업을 중단합니다. 이 값은 전체 설치의 최소 RAM 실측값이나
순간적인 메모리 증가를 막는 운영체제 제한을 뜻하지 않습니다.
RAM 사용 상한이 필요하면 WSL·컨테이너 등의 실제 제한을 사용자·운영자가 설정합니다.
실행 시간 예산은 자료 선택과 확장 계획에 사용하며 설치기가 시간 제한을 강제하지는 않습니다.
기본 패키지·모델·이미지·DB의 공간과 선택 자료의 증가분을 구분하고, 첫 실행의 실측으로
다음 구축 범위를 정합니다.
CPU 프로필의 연산 스레드는 사용자가 지정하지 않으면 2개입니다. 개인 PC에서 별도 한도를
지정하지 않는다면 `RESOURCE_ARGS=(--target pc)`로 둡니다. 서버는 [필수 한도](#installation-target)를,
전체 구축은 선택 범위에 맞는 한도를 지정하세요.

저장소·가상환경·pip/Hugging Face 캐시·임시 파일과 읽을 수 있는 Docker 저장 위치를 함께
확인합니다. 접근할 수 없는 daemon 저장 위치나 WSL 밖 메모리는 별도로 확인합니다. 자원 기준은
`logs/common/bootstrap/resource-budget-<프로필>-<smoke|work>.json`에 저장하고 재개 때
유지합니다. 캐시 위치나 한도를 바꾸면 기존 실행과 다른 계약으로 판단해 거절합니다.
준비 중 새 파일시스템의 Docker 저장소가 확인되면 기존 기준값을 보존한 채 그 저장소의 기준을
추가합니다. 다음 단계와 재개에서도 저장된 기준 전체로 사용 증가량을 계산합니다.
부족해지면 현재 작업을 중단하고 검증된 다운로드 구간과 단계 산출물을 보존합니다. 업무용 단계의
부분 산출과 상태를 확인한 뒤 [8절](#retry-work-build)에 따라 재개합니다. 기준·상태 파일은 보존합니다.
외부 서비스나 다른 프로세스는 자동으로 정지하지 않습니다.

소량 검증 뒤 추가 업무 구축을 선택했다면 **업무용으로 새로 받은 소스의 저장소 루트**로
이동합니다. 연습용 하위 셸을 열었다면 먼저 `exit`로 종료합니다. 설치 전에는 배포본의
회의 목록과 `--preview`로 폴더를 고르고, 6절의 `--plan`으로 선택 범위를 저장합니다.
실제 구축 전에 추가 수집량·선행 조건·자원 한도를 검토하고 범위를 확정합니다.

#### 지원 경로와 선행 입력

다음 예시는 Bash 배열이며 **한 가지**만 선택합니다. 지원표에는 회사명 정규화와
CQ에 필요한 선행 입력도 함께 표시했습니다.

| 하려는 작업 | 현재 지원 경로와 조건 |
|---|---|
| RAN1~5 TS/TR의 제한 구축 | `--build-mode bounded`와 각 WG·자료 종류·규격·Release를 명시. `--document`로 자료별 Release와 TS/TR 혼합을 선택하고 전용 경로·범위별 검사를 사용 |
| RAN1~5 회의 TDoc의 제한 구축 | `--build-mode bounded --data-kind tdoc`와 닫힌 회의 번호 범위 또는 정확한 폴더를 명시. 선택 회의의 Phase-1·6과 범위별 검사를 사용 |
| 빈 DB에 RAN1 전체 업무 구축 | `--build-mode full --scope RAN1` 또는 기준 목록 안의 회의 번호 구간을 명시. 전체 실행에는 원래 CQ가 요구하는 회의가 반드시 포함되어야 하며, 빠지면 실행이 거절됨 |
| 빈 DB에 RAN2~5 전체 업무 구축 | `--build-mode full --scope RAN2`처럼 해당 WG를 명시. 자체 회사 별칭으로 독립 구축 |
| RAN1~5 최종 회의록의 제한 구축 | `--build-mode bounded --data-kind meetings`와 회의 범위·폴더. 원래 Phase-1 메타데이터·Phase-2 결정과 선택 범위 검사 |
| RAN1~5 CR의 제한 구축 | `--build-mode bounded --cr-pack WG:Release:공식ZIP_URL`. CR 문서·본문 검사와 TS 절 관계 검사를 구분 |
| RAN1~5 이메일의 제한 구축 | `--build-mode bounded --mail-message WG:archive_code:msg_id`. 정확 메시지의 독립 메일 KG·본문 VDB |
| 여러 자료의 첫 연결 확인 | 5.1절의 고정 대표 입력. 업무 자료를 선택하는 위 경로와 별도 검증 |
| 전체 경로에서 회의 번호 범위를 지정한 최초 구축 | `full`의 회의·TDoc 파생 데이터 선택 기능. 선택 WG의 다른 자료 수집과 CQ 선행 조건도 적용 |
| 전체 업무 구축 DB에 회의 한 개 추가·갱신 | [갱신 안내의 Phase-10](internal_update_guide.md#2-회의-자료-갱신). bootstrap의 저장 범위를 바꾸는 작업과 구분 |
| 제한 TDoc DB에 회의 추가 | [갱신 안내](internal_update_guide.md)의 별도 추가 범위 기록을 사용. 최초 bootstrap 계약을 보존 |

Feature 적재는 선택 WG의 실제 관계 양 끝 항목(엔드포인트)과 원문 SHA·인용을 확인한
단언을 연결합니다. 범위 밖 단언과 근거 부재는 실행 기록에 구분합니다.
RAN2의 Capability 적재에는 TS 38.306과 `ran2_ts_sections`가 필요하며, 다른 WG만
선택하면 이 RAN2 입력을 열지 않습니다. 전체 manifest 검증은 모든 검토 원문을 갖춘
환경에서 수행합니다. 원문·단언의 관계는 [온톨로지 안내](internal_ontology_guide.md),
실행 완료 여부는 [완료 확인 조건](internal_deployment_readiness.md#최신-작업-소스의-최종-인수-조건)을 따릅니다.

#### 전체 WG 구축을 선택한 경우

**전체 WG와 전체 회의를 필터 없이 선택한 경우**(`scope.json`의 `full: true`)에만
`doctor.py`가 과거 개발 환경의 **디스크 사용량 약 539 GB**를 사전 점검 기준으로 적용합니다.
저장소 약 469 GB(원본·해제 319, 파싱 136, 온톨로지 입력 14)와 Docker 볼륨 약 70 GB
(Qdrant 62, Neo4j 8)가 같은 파일시스템에 있으면 두 값을 합산하고, 분리돼 있으면 각각 확인합니다.
새 구축의 최대 디스크 사용량, 최소 RAM과 CPU 처리 시간은 별도 측정이 필요합니다.

아래 예시는 많은 자료를 수집하는 전체 구축입니다. `--scope RAN1`만으로 신규 전체 구축을
선택하지 않도록 `--build-mode full`을 함께 명시합니다. 회의 필터는 TS·TR·CR·메일을 줄이지
않으며, WG 의존 관계와 원래 CQ 범위를 충족하는 조합으로 진행합니다.

```bash
# RAN1의 전체 회의와 RAN1 TS·TR·CR·메일
SCOPE_ARGS=(--build-mode full --scope RAN1)
```

```bash
# RAN1의 100~123 회의와 RAN1 TS·TR·CR·메일
SCOPE_ARGS=(--build-mode full --scope RAN1:100-123)
```

이 회의 번호 구간은 현재 초기 목록에서 39개 회의 폴더를 선택하며, 원래 RAN1 CQ의 필수 회의 번호를
포함하는 사전 검사를 통과합니다. 실제 원문 수신·CQ 실행·KG·VDB 구축은 뒤의 설치 단계에서
각각 확인합니다.

```bash
# RAN1·RAN2의 전체 회의와 각 WG 자료
SCOPE_ARGS=(--build-mode full --scope RAN1 --scope RAN2)
```

```bash
# 현재 단계 목록에 포함된 RAN1~5·TSG_RAN 전체
SCOPE_ARGS=(--build-mode full --scope RAN1 --scope RAN2 --scope RAN3 --scope RAN4 --scope RAN5 --scope TSG_RAN)
```

범위 인자를 생략하면 이미 저장된 범위를 재사용합니다. 기존 실행을 재개할 때는 저장된 계약을
유지하고 `--scope`·`--build-mode`를 새로 덧붙이지 않습니다. 저장 범위가 없는 첫 준비와 미시작 범위 변경에서
전체 구축을 선택할 때는 위처럼 `--build-mode full`과 WG를 명시합니다.

개별 범위의 기능은 그 PC에 구축한 자료 안에서 사용합니다. 모든 WG를 이용하는 cross-WG 질문은
필요한 WG의 그래프·컬렉션을 함께 구축해야 합니다. 각 RAN WG는 독립적으로 선택할 수 있습니다.
기존 RAN1 회사 별칭 파일이 있으면 다른 WG의 회사 정규화에도 참고하며, 사용한 파일의 SHA를
실행 기록에 남깁니다. `TSG_RAN` 영향 계산에는 다섯 WG의 TS 절 컬렉션이 필요하므로 RAN1~5도 선택합니다.

회사 노드와 기고 관계는 기본적으로 선택 입력에서 기고가 10건 이상인 회사를 대상으로 만듭니다.
소량 원문으로 회사를 포함한 연결을 시험하려면 최초 구축 전에 아래처럼 기준을 조정할 수 있습니다.

```bash
SCOPE_ARGS=(--build-mode full --scope RAN2 --min-company-tdocs 1)
```

이 설정은 회사별 최소 기고 건수를 바꾸며, 회의·규격·메일 수집량은 기존 범위 조건을 따릅니다.
기준은 `scope.json`에 저장되어 회사 생성과 기대 식별정보 검증에 함께 적용됩니다.
구축 시작 후에는 고정되므로, 다른 기준으로 비교할 때는 별도 환경에서 새로 구축합니다.

| 표기 | 회의 목록 선택 |
|---|---|
| `RAN1` | RAN1 전체 |
| `RAN1:110-120` | 110~120; bis 회의가 있으면 같은 숫자 범위에 포함 |
| `RAN1:110-` / `RAN1:-99` | 시작 또는 끝이 열린 범위 |
| `RAN1:115` | 115와 목록에 있는 같은 번호의 bis 회의 |
| `TSG_RAN` | plenary 전체; 번호로 제한하지 않음 |

<a id="meeting-folders"></a>

#### 본회의·bis·전자회의 폴더를 정확히 선택

`--scope`는 WG마다 한 번씩 사용합니다. `RAN1:115`는 115와 같은 번호의 bis 회의를 함께
선택합니다. 본회의·bis·전자회의를 구분하거나 떨어진 회의만 고르려면 설치 전에 배포본의
목록에서 정확한 폴더명을 확인하세요. 다른 WG는 파일명의 `ran1`을 `ran2`~`ran5`로 바꿉니다.

```bash
cat scripts/common/bootstrap/seeds/meeting_list_ran1.txt
```

공식 폴더명, 원래 표기를 보존한 회의 ID, 정규화한 회의 ID를 구분합니다.
코로나 시기 전자회의의 `e`·`Electronic`과 RAN5의 개최지·이중 밑줄도 실제 폴더명에 따라
선택합니다. 본문 검색에는 보존형 ID가, KG의 `canonicalMeetingNumber`와 갱신에는
정규화한 ID가 사용될 수 있으므로 필터가 비교하는 필드를 먼저 확인하세요.

| 공식 회의 폴더 | 원래 형식을 보존한 ID | 정규화한 ID |
|---|---|---|
| `TSGR1_100_e` | `RAN1#100-e` | `RAN1#100` |
| `TSGR1_104b-e` | `RAN1#104b-e` | `RAN1#104b` |
| `TSGR4_94_eBis` | `RAN4#94bis-e` | `RAN4#94bis` |
| `TSGR5_86_Electronic` | `RAN5#86-e` | `RAN5#86` |
| `TSGR5__107_Malta` | `RAN5#107` | `RAN5#107` |

`b`·`bis`는 같은 번호의 본회의와 구분하고 목록의 표기를 그대로 사용합니다.
full 경로의 기존 자료에서 여러 폴더가 같은 정규화 ID를 가리키면 각 폴더의 자료를 보존하고
원문·파싱·KG·VDB를 대조할 때 정규화 규칙을 적용합니다.
제한 TDoc 구축과 회의 추가에서는 같은 정규화 ID의 폴더를 함께 선택하면
거절하므로, `--meeting`이나 `--exclude-meeting`으로 실제 사용할 폴더 하나를 선택하세요.
구현과 추가 예시는
[회의 ID 정규화 기준](../../tsg/build/standards/meeting_id_normalization.md#3-정규화-규칙)을 따릅니다.

| 옵션 | 선택 방법 |
|---|---|
| `--meeting WG:폴더` | 명시한 폴더만 포함. 같은 WG에 여러 번 주면 그 폴더들을 함께 선택 |
| `--exclude-meeting WG:폴더` | 해당 폴더 제외. 여러 번 지정 가능 |

폴더 조건은 `--scope`의 WG·숫자 구간 안에서 적용합니다. 목록에 없는 이름, 구간 밖 조건,
같은 폴더의 포함·제외 중복은 입력 오류로 종료합니다. 아래 예시는 RAN1의 #114·#116 본회의만
선택한 범위를 미리 봅니다. **부분 수집·파싱용 범위**이며, 전체 구축의 원래 CQ에 필요한 회의는
뒤의 사전검사에서 별도로 확인합니다.

```bash
SCOPE_ARGS=(--build-mode full --scope RAN1 --meeting RAN1:TSGR1_114 --meeting RAN1:TSGR1_116)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

6절에서 업무용 사본의 `--plan`을 마치고 프로필에 맞춰 `PY`를 지정한 뒤에는 아래 명령으로
RAN1 전체 목록과 저장된 범위의 선택 폴더를 차례로 조회할 수 있습니다. 두 명령 모두 읽기 전용입니다.

```bash
"$PY" -B scripts/common/bootstrap/prepare_scope.py --list-meetings RAN1
"$PY" -B scripts/common/bootstrap/prepare_scope.py --show --details
```

포함·제외 조건도 설치 명령에 같은 `SCOPE_ARGS`로 전달합니다. 모든 범위 인자를 생략하면
폴더 조건까지 재사용합니다. 구축을 시작하기 전에 전체 범위를 바꾸려면 `--build-mode full`과
새 `--scope`·필요한 폴더 조건을 함께 지정하고 계획을 다시 확인합니다.
구축 시작 후에는 회의 폴더 조건도 고정됩니다.

<a id="회의-범위가-적용되는-원천"></a>

#### full 경로에서 회의 범위가 적용되는 자료

다음은 `--build-mode full`의 회의 범위 규칙입니다. [제한 TDoc 구축](#회의tdoc부터-시작하는-작은-업무-구축)은
위의 전용 절차를 따릅니다.

full 경로의 회의 범위는 추적된 수집 목록 안에서 선택합니다. 현재 목록은 RAN1 84~123, RAN2 93~132,
RAN3 91~130, RAN4 78~117, RAN5 76~110입니다. 이 목록은 배포본에서 사용하는 기준 입력이며 원격의 최신
모든 회의를 자동 포함한다는 뜻은 아닙니다. 기준 밖 끝점을 주면 경고하고 목록 안에 존재하는
회의만 선택하므로 6절 준비 후 `--show --details`로 실제 선택 목록을 확인합니다.

| 자료·산출물 | 회의 범위의 적용 |
|---|---|
| 회의 문서·TDoc 목록, 그 자료에서 만든 TDoc KG·결정 KG·TDoc VDB | 선택한 회의 목록으로 준비한 입력을 처리 |
| TS·TR·CR·메일과 그 파생 KG·VDB | 고른 WG의 해당 전체 자료. 회의 범위로 축소하지 않음 |

**규격·release를 골라 원문만 받기:** TS/TR 독립 수집기는 `--specs`, `--min-release`,
`--max-release`, `--releases`를 제공합니다. 실제 명령과 선택 조건별 수집 기록은
[규격 다운로드 안내](../../tsg/build/phase-0/step_3_specs_download.md)를 따릅니다.
이 옵션은 원문 수집에 적용합니다. 해당 원문만으로 전체 bootstrap의 KG·VDB 범위를
자동 설정하는 옵션은 `--scope`와 별개입니다. 개인 구축 흐름을 더 좁힐 때는 생성·적재·CQ의
입력 계약까지 함께 설계하고 [에이전트 작업 안내](internal_agent_workflow.md)에 따라 검증하세요.

이 범위는 **새 선별 소스와 빈 데이터 영역**에서 준비한 입력을 전제로 합니다. 압축 해제·일부
파서·벡터 생성 단계는 입력 폴더의 파일 전체를 열거하므로, 다른 범위의 원문·파싱 결과를 먼저
복사해 놓고 `--scope`만 지정해도 기존 파일이 자동으로 걸러지는 것은 아닙니다.

#### 원래 CQ의 필수 회의 확인

**전체 업무 구축에는 원래 CQ에 필요한 회의도 포함하세요.** 질문의 Meeting·AgendaItem이 가리키는 회의가
선택 범위에 있어야 합니다.
검사는 `meetingNumber`와 Meeting의 `canonicalMeetingNumber`에 명시된 회의를 함께 대조합니다.
`RAN1:100-120`은 #121을 요구하는 Phase-1·2·4 문항의 회의를 제외하여 전체 실행이
거절됩니다. `--plan`은 누락을 표시하고, 실제 설치는 준비된 범위를 모델·원문 수신 전에 검사합니다.
범위 포함은 사전 조건이며 원문·정확한 회의 표면형과 CQ 결과는 각 원래 gate가 확인합니다.

다음은 **차단 동작을 확인하는 계획 예시**입니다. 저장소 루트에서 앞 절의 CA·프록시와
[공통 준비](#bounded-examples)의 `PROFILE_ARGS`·`RESOURCE_ARGS`를 설정합니다. 설치 준비는
venv·패키지·`.env`·선택 목록을 만듭니다. 하위 셸을 닫으면 기존 셸의 변수는 그대로 유지되지만,
`--plan`이 저장한 예시 범위는 `scope.json`에 남습니다. 원문·KG·VDB 구축은 진행하지 않습니다.

```bash
(
  case "${PROFILE_ARGS[*]}" in
    '--profile cpu') PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python" ;;
    '--profile gpu') PY="$PWD/scripts/common/bootstrap/.venv/bin/python" ;;
    *) printf '%s\n' '5.2절에서 선택한 PROFILE_ARGS를 먼저 설정하세요.' >&2; exit 2 ;;
  esac
  SCOPE_ARGS=(--build-mode full --scope RAN1:100-120)
  PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --plan || exit 1
  "$PY" -B scripts/common/bootstrap/prepare_scope.py --show || exit 1
  "$PY" -B scripts/common/bootstrap/run_bootstrap.py --check-scope
)
```

이 예시의 마지막 명령은 #121 누락을 알리고 종료 코드 2로 끝나는 것이 정상입니다.
`--check-scope`는 원래 CQ의 회의 범위를 검사하며 다운로드·적재·CQ 실행 결과를 판정하지
않습니다. 실제 구축으로 진행할 때는 필요한 회의를 포함하도록 `SCOPE_ARGS`를 다시 선택하고
6절의 plan과 범위 확인을 수행합니다. 일부 단계만 시험하는 경우는 8절의 `--until` 안내를 따르며,
그 결과는 해당 부분 실행으로 기록합니다.

처음부터 다른 범위를 구축하려면 새 소스 폴더와 **새 PC 또는 독립 DB namespace**를 함께 준비합니다.
범위는 구축 단계가 시작된 뒤 변경할 수 없습니다. 상태 JSON 삭제나 기존 볼륨 재사용으로 바꾸지 않습니다.

### 5.3. 원문 검토가 필요한 개인 입력

자동으로 수집한 자료와 사람이 원문을 읽고 판단해야 하는 입력을 구분합니다.
각 PC에서 받은 원문을 바탕으로 Feature의 확정 구성 관계, Procedure의 정밀 유형,
E5 메일 질문의 검토 입력을 준비합니다. 검토 입력에는 판단과 원문 근거를 함께 기록합니다.
빈 `.example.json` 양식과 로컬 검토 입력의 위치는
[온톨로지 안내](internal_ontology_guide.md#개인-원문에서-검토-입력-만들기)를 따릅니다.

검토 입력을 갖춘 뒤 해당 적재·CQ 결과를 확인합니다. 검토 입력이 없는 상태의
`awaiting_local_review`는 개인 검토 입력을 기다리는 상태입니다.
전체 bootstrap에 E5를 포함하려면 아래 순서대로 메일을 E0 경로로 수신·정규화하고,
AI와 검토 입력을 작성한 뒤 실제 구축을 시작하세요.
5.1절의 소량 검증은 메일 한 메시지의 구성요소 검사까지 수행하며, E5의 업무용 검토 입력은 아래 절차로 준비합니다.

#### E5를 포함하는 최초 구축의 준비 순서

먼저 6절의 `--plan`으로 설치 venv와 선택 범위를 준비한 뒤, 7절의 실제 최초 구축 전에
RAN1의 E0 원문·정규화와 검토 입력을 고정합니다. E5 직접 채널 질문 단계는 현재 RAN1에서
실행됩니다. 아래는 **업무용 RAN1 메일 자료 수집을 선택한 경우**의 선행 명령이며,
소량 `--smoke`는 지정한 메일만 받으므로 전체 메일 수집 동의와 구분합니다. 메일 수집은 해당 WG의 NR 시작
아카이브부터 사용하며, 회의 범위로 줄어들지 않습니다.

```bash
: "${PY:?6절에서 선택한 설치 가상환경의 Python 경로를 먼저 지정하세요}"
EMAIL_E0=scripts/tsg/RAN/email/common/phase-0
"$PY" -B "$EMAIL_E0/run_pipeline.py" --wg RAN1 --step 1,2,3,4 --retry-failed
"$PY" -B "$EMAIL_E0/06_strip_quotes.py" --wg RAN1
"$PY" -B "$EMAIL_E0/07_download_attachments.py" --wg RAN1
"$PY" -B scripts/common/data-integrity/recover_mislabeled_archives.py \
  --apply --scope-file logs/common/bootstrap/scope.json
"$PY" -B "$EMAIL_E0/08_build_threads.py" --wg RAN1
"$PY" -B "$EMAIL_E0/09_link_thread_attachments.py" --wg RAN1
"$PY" -B "$EMAIL_E0/10_normalize_threads.py" --wg RAN1
"$PY" -B "$EMAIL_E0/verify_normalization.py" --wg RAN1
```

각 명령이 성공한 뒤 다음 명령으로 진행하고, 수집 실패는 같은 자료의 재시도 절차로 해결합니다.
그다음 [개인 원문 검토 입력](internal_ontology_guide.md#개인-원문에서-검토-입력-만들기)에 따라
실제 JSON을 작성하고 `--question-digest`·`--check-review`로 검사합니다. 이 선행 준비는 E0
도구로 직접 수행하고, bootstrap 실행 시 생성되는 상태 파일 `logs/common/bootstrap/state.json`이
생기기 전에 마칩니다. bootstrap의
부분 `--execute`로 상태를 먼저 고정하면, 뒤에 E5 검토 입력을 추가했을 때 실행 식별정보가 달라져
재개 검사가 거절합니다. 이미 상태가 생겼다면 상태를 지우거나 편집하는 대신 8절의 복구
절차를 적용합니다.

이후 7절의 전체 실행은 같은 PC의 수신 자료를 재사용하며, 원래 수집·정규화·CQ 단계에서
다시 검사합니다. 검토 입력 고정은 원문 검사 완료이고, E5의 실제 벡터 측정·CQ 결과는 전체
실행의 해당 단계에서 확인합니다.

## 6. 실제 범위의 설치 준비와 계획 확인

**준비:** 저장소 루트에서 앞 절의 CA·프록시와 5.2절의 `PROFILE_ARGS`·`SCOPE_ARGS`·
`RESOURCE_ARGS`를 같은 Bash 세션에 준비하세요. 미리보기에서 확인한 값을 그대로 사용합니다.
첫 TDoc 구축은 [목록까지만 진행하는 계획](#bounded-tdocs)을 사용합니다. 그 외에는 아래 명령으로 준비합니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --plan
```

**명령의 범위:** `--plan`은 설치 준비 명령입니다. 가상환경·패키지를 실제 설치하고 `.env`, 초기 목록과 scope를
저장합니다. 모델 가중치·3GPP/메일 자료·DB 구축 단계는 실행하지 않습니다. 기본 네트워크
점검은 수행하므로 완전한 오프라인 조회 명령과는 구분합니다.

프록시 환경에서 패키지 수신 중 `range_status_200`이 발생하면
[Range 없는 전체 다운로드 예시](#wheel-full-download)를 사용합니다. 해당 절에는
TS 한 규격과 TDoc 한 회의의 완성된 명령, 기존 선택을 유지하는 방법과 실행 후 확인 절차가 있습니다.

| 출력 구간 | 하는 일 / 기대 결과 |
|---|---|
| `1. 파이썬` | 선택한 Python 판본과 CPU/GPU 프로필 호환성 확인 |
| `2. 가상환경과 패키지` | CPU는 `scripts/common/bootstrap/.venv-cpu`, GPU는 `scripts/common/bootstrap/.venv`를 생성하거나 기존 판본을 재검사. 고정 pip·패키지 설치와 `pip check`. 전송이 끊기면 자동 재개 또는 검증된 wheelhouse 경로 사용 |
| `3. .env` | 템플릿에서 0600 파일 생성. 비어 있는 Neo4j 비밀번호만 무작위 생성하며 값을 화면에 표시하지 않음 |
| `4. 범위` | `초기 입력 N개를 준비했다`와 선택 WG 출력. 이미 같은 파일은 재사용 |
| `5. 점검` | `OK · WARN · FAIL` 집계. 모델이 아직 캐시에 없으면 실제 구축 때 자동으로 받는다고 안내합니다. 모델 접속 실패와 이미 있는 파일의 불일치는 별도로 확인합니다 |
| `6. 계획(구축 작업 미실행)` | `p0…@RAN1` 등의 실제 단계, 남은 단계 수, 입력·env·미결 또는 CQ 회의 누락을 표시 |

패키지 설치나 범위 준비 자체가 실패하면 plan도 중단됩니다. 업무용 범위 구축에서는 **그 업무 소스의
저장소 루트 `.env`**에 있는 `NEO4J_PASSWORD`를 안전하게 보관합니다. 계정은 `neo4j`입니다.
새 DB의 초기 비밀번호를 직접 지정할 때는 첫 글자에 `-`를 쓰지 마세요. Neo4j가 옵션으로 인식합니다.
비밀번호 환경변수가 이미 있으면 그것이 먼저이며 설치기가 `.env`에 대신 저장하지 않으므로
이후 터미널에서도 같은 값을 제공해야 합니다. **smoke 검증 DB는 5.1절의
`<실행폴더>/source/.env`를 사용합니다.** 기능 연습에서는 5.1절의 실행 명령을 사용해 이전 DB의
환경변수가 검증용 자격증명을 덮어쓰지 않게 합니다.

**결과 확인:** 선택한 `PROFILE_ARGS`에 맞는 Python 경로를 `PY`에 저장합니다.
이후 도구는 이 Python으로 실행하세요.

```bash
case "${PROFILE_ARGS[*]}" in
  '--profile cpu') PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python" ;;
  '--profile gpu') PY="$PWD/scripts/common/bootstrap/.venv/bin/python" ;;
  *) printf '%s\n' '5.2절에서 선택한 PROFILE_ARGS를 먼저 설정하세요.' >&2; exit 2 ;;
esac
"$PY" -m pip check
"$PY" scripts/common/bootstrap/prepare_scope.py --show
"$PY" -B scripts/common/bootstrap/run_bootstrap.py
```

`pip check`의 기대 출력은 `No broken requirements found.`입니다. 나머지는 선택 범위와 계획을
조회합니다. 마지막 두 조회는 모델·DB를 쓰거나 새 scope를 저장하지 않습니다.

RAN1 전체 업무 구축 계획에는 회사 정규화 뒤 `p1.prepare.agendas`가 이어집니다. 구축 입력으로 준비한
선택 회의의 TDoc 목록과 최종 보고서를 실행 기록의 SHA와 대조하고, 보고서에서 검증한 상위 의제를
자동으로 준비합니다. 다음 `p1.prepare.counts`는 이 목록까지 포함해 JSON-LD 생성 전
예상 건수를 확정하고 해시로 기록합니다. 원문 의제 목록은 설치기가 관리하며 재개 시 같은 근거를 확인합니다.

일반 설치는 계획에 출력된 다음 설치 명령으로 진행합니다. 배포 담당자와 코드를 변경한 사람은
**패키지를 준비한 다음** 소스 정적 검사를 실행합니다. 이 검사는 PyYAML 등 설치 프로필에서
준비한 패키지를 사용합니다.

```bash
# manifest가 있는 선별 소스 후보
"$PY" -B scripts/common/bootstrap/check_stage_graph.py --all --source-manifest internal_release_manifest.json
"$PY" -B scripts/common/bootstrap/check_input_stage_order.py
"$PY" -B scripts/common/data-integrity/check_stage_dataflow_order.py
```

Git 배포자가 manifest를 제공하지 않는 별도 소스 배포를 확정한 경우에만 첫 명령을
`"$PY" -B scripts/common/bootstrap/check_stage_graph.py --all`로 사용합니다. 이 모드는 실제 추적 파일과
Git HEAD를 확인하므로 아직 커밋이 없는 설치용 압축본에는 사용하지 않습니다.
정적 검사 exit 0은 코드·입력 생성·실행 순서의 정합성을 뜻하며 데이터 구축 완료 확인과 구분합니다.

유지보수용 `run_all_integrity_checks.py`는 등록된 검증기와 단위 시험을 실행합니다.
이 실행기의 `dead_code` 검사는 별도 기준값을 요구합니다. 배포본에서 기준값이
없어 실패하면 [기준값 관리 안내](../baselines/README.md#소스-배포본의-기준값)에 따라 검토하고,
설치를 진행하려고 `--freeze`로 현재 후보를 그대로 승인하지 않습니다.

## 7. 실제 구축 시작

**준비:** 계획에서 고른 범위·자료 유형별 수집량·필수 회의·자원 한도를 확인하세요.
5.3절의 개인 검토 입력이 필요한 경로라면 그 준비를 마친 다음 실행합니다.
에이전트는 계획에 출력된 명령을 실행합니다. 첫 TDoc 구축에서는 `--until bounded.meetings.urls`를
유지하고, 목록을 검토한 뒤 아래 명령으로 원문 수신을 시작합니다. 오래 걸리는 실행은 프로세스를
유지할 수 있는 명령 도구나 일반 터미널의 Bash를 사용합니다. 실행 도구가 장시간 작업을 유지하지
못하는 환경에서는 사용자에게 같은 명령의 터미널 실행을 요청합니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}"
```

plan과 같은 명령에서 `--plan`을 뺀 형태입니다. `install.sh`에는 `--run` 옵션이 없습니다.
준비된 가상환경·범위·설정을 재사용합니다. `running`·`failed` 단계가 남았다면 기존 프로세스가
종료됐는지와 부분 산출물을 확인하고 8절에 따라 `--retry-step 단계@WG`로 재개합니다.
실제 실행은 준비된 CQ 회의 범위를 확인한 뒤 고정 모델을
수신·검증합니다. doctor의 FAIL이 있으면 구축을 시작하지 않습니다. 그 뒤 실행기가 코드·scope·
입력·모델 식별정보와 빈 DB 조건을 확인하고 단계별 수집·파싱·적재·gate를 실행합니다.

중간 출력의 예시는 다음 형태입니다. 단계 수·건수·걸린 시간은 실제 범위에 따라 달라집니다.

```text
== 4a. 선택한 CQ의 회의 범위
CQ 회의 범위 OK · 검사 단계 …개 · 검증 대상 회의 …개
== 5. 점검(bge-m3 받기 포함)
모델 검증: … · 10개 파일 · … bytes
OK … · WARN … · FAIL 0
== 6. 구축 실행
=== p0.…@RAN1 (collect) ===
```

자료·의미·검사 조건이 갖춰지지 않으면 해당 단계에서 멈춥니다. 특히 TR 정형 CSV는 원문 식별정보·
직접 인용·편집 결과·전수 coverage와 독립 검토가 수용되어야 생성합니다. `unresolved`나 거절을
빈 CSV·가짜 `NoChange`로 바꾸지 말고, 그 단계의 필요한 자료와 승인 에이전트 결과를 확인합니다.

**업무용 구축 진행 확인:** 상태 파일은 `logs/common/bootstrap/state.json`, 단계 출력은
`logs/common/bootstrap/steps/<단계>@<WG>.log`입니다. 아직 실행하지 않은 단계의 로그는 없습니다.
일부 모델·패키지 캐시와 상태 파일은 재개용 입력이므로 진행 중 정리하지 않습니다.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --status
```

이 명령은 로컬 기록에서 단계 집계·실행 중 또는 실패한 단계·회의 수신 상황을 제한된 요약으로
보여 줍니다. `--json`을 추가하면 구조화된 요약을 받습니다. 네트워크·DB 접속과 상태 갱신은
없습니다. 수신 수와 실패 집계는 저장된 기록을 기준으로 하며, 실제 파일의 SHA를 다시 확인하는 작업은
재개 실행에서 수행합니다. `running`은 기록된 단계 상태이므로 실제 실행 여부는 기존 터미널과 함께 확인합니다.
에이전트는 이 요약과 필요한 오류 부분만 읽고, 로그·회의 목록·상태 JSON 전체를 반복해서
가져오지 않습니다. 실행 중인 명령을 중복 시작하거나 임의로 `&`를 붙여 백그라운드로 전환하지 않습니다.

RAN1~5의 Phase-7 TS 임베딩 진행 출력은 모델 초기화·계산·휴식·업로드 상태를 구분하고,
긴 처리 중에는 약 30초마다 상태를 알립니다. 완료 건수는 해당 처리가 성공한 뒤 증가합니다.
`남은 임베딩`은 완료한 본문의
문자 수와 계산 처리량으로 추정하며, 설정된 휴식은 포함하고 초기화·업로드·후속 검사는 제외합니다.
업무 구축에서 배치 대기 비율은 기본적으로 CPU에서 0, CUDA에서 0.5입니다. 예를 들어 GPU로
20초 계산하면 10초 쉽니다. `SPECTRA_GPU_REST`로 조정할 수 있습니다. 휴식 중에는 CPU 사용량이
0에 가까울 수 있습니다. 단계 로그에서 상태를 먼저 확인하세요. Qdrant 포인트 수는 업로드 후에 늘어납니다.

## 8. 중단·실패와 재개

업무용 구축 기록에 `running`·`failed`가 남으면 아래 단계 재시도를 사용합니다.
별도 CLI를 호출하는 판정 단계의 연결 오류는 [4.3절](#agent-connection-recovery)에서 확인합니다.
소량 검증을 다시 실행하려면 [5.1절의 전용 자원 정리 절차](#51-대표-자료로-소량-구축을-검증한다)를 따릅니다.

먼저 같은 저장소 루트로 돌아와 이전과 같은 환경 설정과 Python을 준비하세요.
`PROFILE_ARGS`·`RESOURCE_ARGS`에도 최초 실행의 프로필, `--target` 지정 여부와 값, 자원 한도를 유지합니다.
아래 재개 명령은 `SCOPE_ARGS`를 생략해 저장된 범위를 사용합니다. 모드 필드가 없는 이전 전체 구축도
저장된 계약 그대로 재개하며, 다른 규격·회의·한도를 적용하려면 기존 실행과 구분해 계획을 검토합니다.
정상 실패와 강제 중단은 저장된 상태가 다를 수 있으므로 아래에서 해당 경우를 고릅니다.
checkpoint는 재개를 위해 저장한 파일·DB 상태의 확인 기록입니다.

<a id="retry-work-build"></a>

### 실패한 단계와 멈출 지점을 확인한다

6절에서 설정한 `PY`로 저장된 상태를 확인합니다. `running`은 마지막 기록입니다. 기존 프로세스가
종료됐는지 먼저 확인합니다.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --status
```

설치 준비 중 멈춰 `running`·`failed` 단계가 없으면 원인을 해결한 뒤 원래 명령을 다시 실행합니다.
단계가 남았다면 요약의 실제 `단계@WG`와 해당 로그에서 원인을 확인합니다. HTTP 403은 접근 거절,
429는 요청량 제한입니다. 5xx·타임아웃은 서버 응답과 통신 상태를 확인합니다. 원인을 해결하고 부분 산출과
checkpoint를 대조한 뒤 현재 범위의 `running`·`failed` 단계에만 `--retry-step`을 지정합니다.
완료 단계는 코드·scope·초기 입력·파일 SHA·DB checkpoint를 대조한 뒤 건너뜁니다.

**부분 실행을 재시도할 때** 처음 실행한 작업 폴더와 코드 버전을 그대로 사용하세요.
코드를 업데이트하면 기존 체크포인트로 재개할 수 없습니다. 실행기는 `--status`에 표시된
`--until`을 자동으로 적용하고 다른 값은 거절합니다. 종료 단계가 기록되지 않았다면 원래 명령의
`--until`을 직접 지정하세요. 저장하거나 지정한 종료 단계가 없으면 재시도 성공 후 선택 범위의 끝까지 이어갑니다.

`run_bootstrap.py`로 직접 범위를 좁혔다면 재시도할 때도 같은 `--wg`와 `--from` 조건을 유지하세요.

예를 들어 5.2절의 RAN1 TDoc 목록 생성이 실패했다면 다음 명령으로 목록까지만 재시도합니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${RESOURCE_ARGS[@]}" \
  --until bounded.meetings.urls --retry-step bounded.meetings.urls@RAN1
```

목록 생성이 끝나면 대상 건수와 자원 한도를 확인합니다. 원문 수신을 진행할 때는 두 옵션을 모두
빼고 저장된 범위로 이어갑니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${RESOURCE_ARGS[@]}"
```

**종료 단계를 지정하지 않은 전체 구축**에서 `p0.meetings.download@RAN1`이 실패한 경우에는
다음 명령으로 재시도하고 나머지 단계까지 진행합니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${RESOURCE_ARGS[@]}" \
  --retry-step p0.meetings.download@RAN1
```

### 강제 중단 또는 산출 변경: 자동 재개를 거절할 수 있다

`Ctrl+C`, 터미널 종료·전원 중단으로 마지막 checkpoint 저장 전에 파일이나 DB가 바뀌면,
`--retry-step`도 거절할 수 있습니다. 이때 `state.json`을 삭제하거나 `done`으로 고쳐 통과시키지
않습니다. 현재 코드·자료·단계 로그와 마지막 checkpoint의 차이를 검토해 담당자와 복구하거나,
새 소스와 독립 DB 환경에서 새로 구축합니다. 복구 방법을 결정하기 전 기존 원본·DB·상태는 보존합니다.

다른 설치·범위 준비가 실행 중이라는 잠금 오류가 나오면 기존 터미널의 작업부터 확인합니다.
동시에 같은 저장소에서 설치기를 두 번 실행하지 않습니다. 잠금 파일을 지우는 것으로 실행 중
프로세스의 잠금이 해제되지는 않습니다.

### 부분 실행과 계획 조회를 구분한다

일부 단계까지만 실제로 실행하려면 설치기의 `--until <단계>`를 사용합니다. 처음 부분 실행에도
5.2절의 예시처럼 동일한 프로필·범위·자원 한도를 전달하여 가상환경·모델·설정 준비를 유지합니다.
원문·KG까지만 선택해도 현재 설치기는 패키지·고정 모델 준비와 환경 점검을 수행합니다.
`--from <단계>`는 실행기 전용 옵션이며 설치기에서는 지원하지 않습니다.
아래는 준비된 전체 업무 구축의 회의 목록 준비 단계까지 계획과 CQ 범위를 조회하는 예시입니다.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --until p0.prepare.meetings
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --until p0.prepare.meetings --check-scope
```

TS/TR 제한 구축에는 자료별 전용 단계 ID를 사용합니다.

| 멈출 지점 | TS | TR |
|---|---|---|
| 원문 변환까지 | `bounded.ts.transform` | `bounded.tr.transform` |
| KG 적재까지 | `bounded.ts.load` | `bounded.tr.load` |
| VDB 구축과 범위 검증까지 | `bounded.ts.cq` | `bounded.tr.cq` |

예를 들어 TS 원문 변환까지의 계획은 다음과 같습니다.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --until bounded.ts.transform
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --until bounded.ts.transform --check-scope
```

TS·TR을 함께 선택한 실행은 TS 단계 뒤에 TR 단계가 이어집니다. `--until`은 그 단계까지의
앞선 선택 작업도 포함합니다. 예를 들어 `bounded.tr.transform` 앞에는 TS의 모든 단계가 있으며,
`bounded.ts.cq`에서 멈추면 TR 작업은 이어서 수행할 단계로 남습니다. KG까지만 필요한 경우에는
TS 또는 TR 한 종류를 골라 해당 `load` 단계까지 실행하는 범위를 검토합니다.

각 예시의 두 명령은 계획과 CQ 범위 확인만 수행합니다. 실제 부분 실행은 설치기의 `--until`로,
재개는 [8절의 해당 명령](#retry-work-build)으로 진행합니다. 기존 구축에서 실행기를 직접 실행하려면
준비된 모델·선행 산출물과 원래 프로필·자원 정책의 환경변수를 먼저 확인하고 검토한 인자에
`--execute`를 추가합니다.
이때 `--check-scope`는 함께 주지 않습니다. CQ 앞에서 끝나는 부분 범위는 이후 CQ를 통과했다는
뜻이 아닙니다. 구축 완료를 확인할 때는 해당 범위의 모든 원래 단계와 gate를 확인합니다.

## 9. 완료 확인과 기능 사용으로 전환

소량 검증의 완료·원문·산출물은 5.1절의 고정 입력과 실행 결과를 기준으로 확인합니다.
아래 단계 계획·CQ 확인은 5.2절에서 선택한 실제 범위 구축에 적용합니다. 제한 구축에서는
선택한 자료의 전용 DAG와 범위 CQ를, 전체 업무 구축에서는 기존 전체 단계와
원래 CQ를 확인합니다.

실행기의 마지막 `고른 단계를 모두 끝냈다.`는 **이번에 선택한 단계**가 종료되었다는 뜻입니다.
전체 범위와 기능의 완료 여부는 아래 명령과 결과로 확인하세요.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py
"$PY" -B scripts/common/bootstrap/doctor.py --no-network
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
curl --fail --silent --show-error --noproxy localhost,127.0.0.1 http://localhost:6333/collections
```

**결과 확인:** 다음을 선택한 업무 범위 기준으로 대조하세요.

1. 계획의 선택 단계가 모두 `done`이고, doctor가 `FAIL 0`인지 확인합니다.
2. 선택 WG의 컨테이너·컬렉션과 실제 노드·관계·포인트 수를 확인합니다.
3. 원래 CQ·gate 로그와 해당 JSON·보고서를 읽고, 받은 원본 목록과 검사 범위를 기록합니다.

부분 실행은 그 단계까지의 결과로 기록합니다. 컬렉션의 존재와 원래 CQ의 통과 여부는
각각 확인해야 합니다.

| 결과 | 위치와 의미 |
|---|---|
| 받은 원문·해제·파싱 | 저장소의 `data/`, `vectordb/parsed/` 선택 파티션 |
| 온톨로지 입력·중간·출력 | `ontology/input/`, `ontology/intermediate/`, `ontology/output/` |
| Neo4j | RAN1~5 Bolt 7687~7691, HTTP 7474~7478; TSG_RAN Bolt 7692, HTTP 7479 |
| Qdrant | HTTP 6333, gRPC 6334; 컬렉션에 등록된 로컬 임베딩(기본 모델 1024차원) |
| DB 영구 데이터 | Docker named volume; 소스 폴더 밖의 daemon 저장 위치 |
| 설치·단계 기록 | 구축 실행 시 생성하는 `logs/common/bootstrap/` 아래 scope·state·단계 로그와 생성·적재 기록 |

선택 구축의 완료는 고른 원문·KG·VDB의 신원과 범위 검사를 기준으로 확인합니다. 전체 구축과
결과를 비교할 때는 공통 규격·Release의 원문 SHA, 파싱한 절·청크·메타데이터, 임베딩 모델·판본·
처리 규칙과 검색 필터를 맞춥니다. 공통 자료의 처리 결과와 corpus 전체의 검색 성능은 각각
실제 산출물·검색 결과로 확인합니다. 검색 후보 집합이 달라지면 순위와 답변의 근거 범위도
달라질 수 있습니다. 소요 시간·메모리·저장공간의 비교는 같은 측정 조건에서 실제 실행한 값을 기록합니다.

같은 원본으로 만들어도 벡터 값의 비트 단위 동일성을 완료 조건으로 쓰지 않습니다. 원문·모델
해시, 그래프/컬렉션 식별정보·건수, 원래 CQ·근거 검사를 대조합니다. 전체 WG를 위한 새 기준 건수와
최대 소요 시간은 해당 구축 실행 후 기록합니다.

구축을 확인했다면 [기능 사용 매뉴얼](internal_user_manual.md)과
[에이전트 안내](internal_agent_guide.md)로 이동하세요. 설치한 venv의 Python으로 작업팩을
만들고 현재 대화에서 수행합니다. 입력을 읽어 판단·작성한 뒤 기능별 검사, 독립 검토,
최종 결과 기록으로 이어갑니다. 보고서의 판단 대기와 `PENDING`은 에이전트가 작성할 입력과
응답 위치를 확인해 이어갑니다. 별도 CLI는 자동 위임을 선택한 경우에 연결하며, 상세 절차와
필요한 산출물은 각 기능의 기준 문서를 따릅니다.

## 10. 문제를 만났을 때

| 증상 | 확인과 다음 행동 |
|---|---|
| 비공개 Git의 `Repository not found`·401·403 | 실제 URL과 초대 수락·읽기 권한, WSL Git이 사용하는 계정·저장된 자격증명 확인. 조직 SSO 적용 시 승인 상태도 확인. [GitHub clone 오류 안내](https://docs.github.com/en/enterprise-cloud%40latest/repositories/creating-and-managing-repositories/troubleshooting-cloning-errors) 참조 |
| `No module named yaml` 등 | 5.1절의 소량 검증 계획 또는 6절의 업무 구축 계획(`--plan`)으로 가상환경을 준비한 뒤, 패키지가 필요한 도구를 설치 프로필의 `"$PY"`로 다시 실행합니다. 소량 검증 미리보기는 시스템 Python으로 실행합니다 |
| `StopIteration`과 프로젝트 루트 발견 실패 | 폴더 루트와 `.git` 유무 확인. 숨김 파일을 유지한 공식 압축본을 다시 풀거나 `git clone` 사용 |
| Python 판본 경고·거절 | `PYTHON=python3.10`과 선택한 가상환경의 실제 Python 판본 확인. 진행한 구축의 환경을 임의 교체하지 않고 재개 계약부터 검토 |
| venv 생성 실패 | `python3.10-venv` 설치와 디스크·쓰기 권한 확인 |
| 패키지 전송 중단 | `Attempting to resume incomplete download`는 자동 재개 안내이며, 설치 뒤 `pip-check` 결과를 확인. 반복 실패하면 회사 CA·프록시·`PIP_CERT` 확인 후 같은 고정 패키지 목록과 캐시로 재실행. `SPECTRA_PYTHON_DOWNLOAD_MODE=bounded`로 해시 검증 다운로드·wheelhouse 기반 설치 방식을 선택 가능 |
| wheel 수신 중 `range_status_200` | 프록시가 부분 다운로드 요청에 전체 응답(HTTP 200)을 보내는 경우입니다. 해시 검증 다운로드의 기본 `auto`는 Range 없는 전체 다운로드로 전환합니다. 처음부터 전체 다운로드를 선택하려면 [완성된 실행 예시와 확인 절차](#wheel-full-download)를 따릅니다 |
| 모델의 aria2 수신 실패 또는 Range 요청에 HTTP 200 응답 | 자동 수신은 aria2가 실패하면 HTTP로 전환하고, 프록시가 Range 요청을 무시하면 전체 파일을 다시 요청합니다. 모델의 크기·고정 해시를 확인한 뒤 캐시에 반영합니다. 전송이 실패하거나 중단되면 같은 revision과 캐시로 재시도하세요 |
| 별도 승인 CLI FAIL | [4.3절의 설정·연결 확인과 실패별 대응](#agent-connection-recovery)을 따릅니다. 해당 판정 단계의 실패는 8절의 기록에 따라 재개합니다 |
| `scripts/common/bootstrap/install.sh: No such file or directory` | `pwd`로 위치를 확인하고 받은 소스의 저장소 루트로 이동합니다. `test -f scripts/common/bootstrap/install.sh`가 성공한 뒤 같은 명령을 다시 실행합니다 |
| 배포 소스의 경로·크기·내용 불일치 | [배포 파일 검사](#release-source-check)에서 실제 폴더와 실패한 파일을 확인하고, 기존 작업을 보존한 채 새 폴더에서 다시 시도합니다 |
| `공식 TS ZIP 다운로드 실패` 또는 이전 버전의 `official TS pinned bytes mismatch` | 배포 소스 검사 이후의 3GPP 수신 오류입니다. 다운로드의 HTTP 상태·바이트 수·응답을 확인한 뒤, 회사 프록시나 접속 상태를 점검하고 같은 고정 입력으로 재실행합니다 |
| 첫 준비에서 범위·모드·자료 선택 안내 후 종료 | [5.2절의 공통 준비와 목적별 예시](#bounded-examples)에서 한 가지를 선택합니다. `--build-mode bounded`와 TS/TR의 WG·규격·Release 또는 자료별 필수 입력을 함께 사용합니다. 예시의 옵션을 삭제해 재시도하지 않습니다. 연결 확인은 5.1절의 `--smoke`를 사용합니다 |
| 규격 번호 형식 오류·`--spec RAN1:38` 거절 | `--spec RAN1:38.214`처럼 정확한 번호를 사용하거나 `--document RAN1:TS:38.214:18`로 선택합니다. 예시 번호를 그대로 대신 쓰기 전에 필요한 규격·WG·Release를 확인합니다. Docker 연결과 별개의 입력 검사입니다 |
| 범위에 필요한 WG가 없음 | TSG_RAN은 RAN1~5를 함께 선택. 각 RAN WG는 독립 선택 가능. 이미 구축을 시작했다면 새 환경의 범위로 계획 |
| CQ 회의 누락 | 출력된 원래 CQ와 회의 번호 확인. 전체 실행은 필요한 회의를 포함한 범위로 준비. 일부 단계 시험과 전체 CQ 완료 확인을 구분 |
| 3GPP 회의 목록의 `CONNECT HTTP 407` 또는 `HTTP 407` | 프록시가 인증을 요구한 상태입니다. HTTPS 연결 터널 단계에서 거절되면 응답 헤더를 확인할 수 없는 경우가 있습니다. 승인된 프록시 주소와 인증 방식부터 확인합니다 |
| 3GPP 회의 목록의 HTTP 401·403 | 401은 인증 요구, 403은 접근 거절입니다. 상태 코드나 일부 헤더만으로 응답이 원문 서버에서 왔는지, 회사 프록시에서 왔는지 단정하지 않습니다. 진단에는 인증·서버 헤더의 유무만 표시하고 값은 남기지 않습니다. 회사의 승인된 접속 방식과 해당 주소의 접근 가능 여부를 확인합니다 |
| 3GPP·ETSI·모델 TLS 오류 | CA·프록시·회사 접근 정책 확인. `verify=False`나 인증서 검사 해제 사용 없이 신뢰 경로 수정 |
| 3GPP 회의 목록의 시간 초과 | 연결이나 응답이 제한 시간 안에 완료되지 않은 상태입니다. 같은 세션의 승인된 프록시 설정과 네트워크 상태를 확인한 뒤, 같은 요청을 다시 확인합니다 |
| `permission denied`와 `docker.sock`·doctor의 `FAIL docker daemon` | 같은 세션에서 `id -nG`·일반 `docker info` 확인. Engine은 [재로그인·UID/GID 확인](#docker-group-session) 후 새 터미널·에이전트 사용. 설치 명령을 `sg/newgrp`로 우회하지 않음. Desktop은 WSL Integration 확인 |
| `process with PID … is still running` | 새 기동 중단 후 `pgrep -a -x dockerd`·대상 종료 로그 확인. 프로세스가 있으면 기동 생략. 정상 종료 후 대상 PID가 사라졌을 때 한 터미널에서만 다시 기동. PID 파일 자동 삭제·프로세스 일괄 종료로 우회하지 않음 |
| `Cannot connect to the Docker daemon` | context·`DOCKER_HOST`와 [선택한 경로의 daemon 기동](#22-docker를-연결한다) 확인. 설치기를 실행할 세션에서 일반 `docker info` 재확인 |
| `service docker: unrecognized service`·`System has not been booted with systemd` | 이 오류만으로 설치·관리 방식을 단정하지 않습니다. `cat /proc/1/comm`, 현재 Docker 연결과 기존 daemon 상태를 확인하고 [2.2절의 해당 관리 경로](#docker-daemon-start)를 선택합니다. 이미 실행 중인 daemon은 유지 |
| `curl (35)`·connection reset과 `download.docker.com`·`get.docker.com` | 회사 CA·프록시·차단 정책 확인. [Ubuntu 저장소 경로](#docker-engine-wsl)의 `docker.io`·`docker-compose-v2` 사용. Docker Hub 이미지 수신은 별도로 확인 |
| `Unable to locate package docker-compose-v2`·설치 후보 없음 | 사내 Ubuntu 미러의 `jammy-updates`·`universe` 제공 여부 확인. 현재 OS에 맞는 저장소를 담당자와 준비 |
| Docker 이미지 수신 오류·registry 접속 reset | 셸의 `curl` 성공과 daemon의 접속은 별개. Engine은 [4.1절](#41-접속-대상과-프록시)의 systemd drop-in/수동 `sudo env` 경로와 [4.2절](#42-회사-ca를-신뢰-저장소에-등록한다)의 daemon CA 확인. 고정 이미지 digest 유지 |
| `TLS handshake timeout` | 인증서 검증 실패와 구분. 올바른 프록시·CA에서도 첫 연결 지연 후 성공할 수 있으므로 [고정 이미지 수신](#고정-이미지-수신을-먼저-확인할-때) 절차로 같은 digest를 한 번만 재시도. 반복되면 daemon 접속 경로 진단 |
| `이미지 수신 명령 실패`·`볼륨 준비 컨테이너 실행 실패`·`소유권 변경 명령 실패` | 오류에 남은 실제 Docker 상세와 실패 단계를 확인. 이미지 오류를 파일 소유권 문제로 처리하지 않음. `chown` 실패가 확인된 경우에만 대상 볼륨·UID/GID·쓰기 권한을 점검 |
| Docker Hub의 `429`·`Too Many Requests` | [Docker의 오류 안내](https://docs.docker.com/docker-hub/troubleshoot/)에 따라 계정 인증과 요청 제한을 확인하고 재시도 간격을 둡니다. 회사가 승인한 레지스트리 미러를 사용할 때도 고정 digest를 유지합니다. 소량 검증을 다시 실행할 때는 5.1절의 전용 자원 정리 절차를 따릅니다 |
| Neo4j `authentication failure`·인증 실패 | smoke 검증 DB는 설치한 배포본의 루트 `.env`가 아니라 **해당 실행 폴더의 `source/.env`** 사용. 업무용 DB는 해당 업무 소스의 설정 확인. `NEO4J_PASSWORD` 등 이전 환경변수가 우선할 수 있으므로 [5.1절의 기능 실행 절차](#51-대표-자료로-소량-구축을-검증한다)에서 재확인. 비밀번호 값은 공유하지 않음 |
| 로컬 Qdrant 연결 실패 | Docker 상태와 `no_proxy`의 `localhost,127.0.0.1` 확인 |
| 벡터 적재에서 `본문이 있는 청크가 없습니다` | 선택한 범위와 파싱 결과의 본문·입력 경로를 확인합니다. TS·CR·TR 적재기는 본문이 전부 빈 입력을 적재 전에 거절합니다. 유효한 입력의 포인트가 이미 모두 적재된 정상 재개는 구분하여 처리합니다. |
| `선택한 TR 파싱 실패`·`선택한 TR의 Phase-5 메타데이터가 없습니다` | 선택한 TR 폴더의 본문 DOCX와 Phase-5 파싱·적재 결과를 확인합니다. 누락 입력을 보완하고 Phase-5부터 다시 실행합니다. 이 누락 검사에서 중단되면 기존 출력은 유지됩니다. |
| 첫 실행에서 기존 DB·컨테이너·볼륨 감지 | 새 PC/독립 daemon·네트워크 사용. 다른 폴더만 만들거나 기존 볼륨을 지워 해결하지 않음 |
| `CUDA 없음` WARN | CPU 경로 사용 여부 결정. GPU 사용 시 Windows 드라이버·WSL GPU 노출과 `nvidia-smi` 확인 |
| `Killed`·종료 코드 137 | 발생 시점과 단계 로그·Windows/WSL 자원 상태 확인. Neo4j 정지 직후라면 `docker inspect`의 `.State.OOMKilled`와 종료 로그로 정지 유예 초과 여부를 구분하고 `docker stop -t 60` 사용. 메모리 부족이 확인되면 배치·worker·허용 자원을 조정하고 8절의 checkpoint 조건으로 재개 |
| TR `unresolved`·독립 검토 거절 | 필요한 승인 CR·회의 결정·TS 편집 결과 원문을 확보하고 해당 입력 생성 단계의 검증을 재시도. 판정을 수작업으로 완화하지 않음 |
| checkpoint·입력 SHA 불일치 | 마지막 단계·scope·코드·자료 변경을 확인. 상태를 편집해 건너뛰지 말고 원인별 복구 또는 독립 환경 새 구축 |

<a id="wheel-full-download"></a>

### 10.1. 프록시에서 Range 없는 패키지 다운로드를 선택한다

패키지 수신 방식은 **선택한 자료·실행 위치·프로필·자원 한도를 유지하며** 바꿉니다.
2~4절의 OS·Docker·CA·프록시 설정을 확인한 뒤 Ubuntu/Linux의 Bash에서 업무용 소스의
저장소 루트로 이동합니다. 아래는 **개인 PC의 CPU로 TS 한 규격 또는 TDoc 한 회의를 처음 준비하거나,
같은 범위의 패키지 수신 실패 뒤 다시 준비하는 완성된 예시**입니다. 목적에 맞는 한 가지를 고르고
규격·Release·회의 폴더·자원 값은 실제 선택으로 바꿉니다. 이미 명령과 범위를 정했다면
**원래 명령에 아래 두 환경변수만 추가**합니다. 최종 회의록을 선택했다면
[회의록 예시](#bounded-reports)의 `--data-kind meetings`와 회의 선택을 그대로 유지합니다.

**TS 38.214, Release 18 한 규격의 준비·계획:**

```bash
SPECTRA_PYTHON_DOWNLOAD_MODE=bounded \
SPECTRA_WHEEL_DOWNLOAD_MODE=full \
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --plan --target pc --profile cpu --scope RAN1 --build-mode bounded \
  --data-kind TS --spec RAN1:38.214 --release 18 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

**RAN1 `TSGR1_121` 한 회의의 TDoc 본문 준비·계획:**
이 경로는 선택한 폴더의 기고문 본문 전체를 처리합니다. 한 회의에도 수천 건이 있을 수 있으므로
[TDoc 선택 안내](#bounded-tdocs)에서 실제 폴더·수집 목록·자원 예산을 확인합니다.

```bash
SPECTRA_PYTHON_DOWNLOAD_MODE=bounded \
SPECTRA_WHEEL_DOWNLOAD_MODE=full \
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --plan --target pc --profile cpu --scope RAN1 --build-mode bounded \
  --data-kind tdoc --meeting RAN1:TSGR1_121 --min-company-tdocs 1 \
  --until bounded.meetings.urls \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

`SPECTRA_PYTHON_DOWNLOAD_MODE=bounded`는 검증된 wheelhouse를 사용하는 설치 방식을,
`SPECTRA_WHEEL_DOWNLOAD_MODE=full`은 wheel 파일에 Range 요청을 보내지 않는 전송 방식을
선택합니다. 파일 크기·SHA·TLS 검증과 자원 한도는 그대로 적용됩니다. 완료한 wheel은 검증 후
재사용하고, 중단된 전체 전송은 해당 파일의 처음부터 다시 받습니다. 기존 Range 부분 파일은
보존하며 전체 수신 파일을 함께 둘 공간도 검사합니다.
5.1절의 소량 검증을 준비하던 중이라면 같은 `--smoke` 명령에 위 두 환경변수만 추가합니다.

**실행 후 확인:** 위 TS·TDoc 준비 예시에서는 패키지 설치 결과의 `python_packages_installed_pip_check_pass`와 마지막
`6. 계획(구축 작업 미실행)` 출력을 확인합니다. 이 명령은 패키지·설정·범위를 준비하며,
모델·원문 수신과 DB 구축은 7절의 실제 실행에서 수행합니다. 모델이 아직 캐시에 없으면
실제 구축 때 받는다고 안내합니다. `FAIL`이 표시되면 6절의 점검 항목에서 원인을 확인합니다.
`--smoke --plan`은 고정 입력 계획과 `phase_coverage`의 `PLANNED` 상태를 확인합니다.
실제 소량 검증은 같은 환경변수를 유지하며 [5.1절](#51-대표-자료로-소량-구축을-검증한다)의 `--smoke` 명령으로 이어갑니다.

계획과 자원 한도 확인을 마치고 실제 구축을 시작하려면 같은 환경변수·프로필·범위·자원 옵션을
유지하고 **선택한 명령에서 `--plan`만 뺍니다.** TS 예시의 실제 구축 명령은 다음과 같습니다.

```bash
SPECTRA_PYTHON_DOWNLOAD_MODE=bounded \
SPECTRA_WHEEL_DOWNLOAD_MODE=full \
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --target pc --profile cpu --scope RAN1 --build-mode bounded \
  --data-kind TS --spec RAN1:38.214 --release 18 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

TDoc 예시는 먼저 다운로드 목록에서 멈춥니다. 건수와 자원 한도를 확인한 뒤 원문을 받으려면
아래 명령에서 `--until bounded.meetings.urls`만 빼고 다시 실행합니다.

```bash
SPECTRA_PYTHON_DOWNLOAD_MODE=bounded \
SPECTRA_WHEEL_DOWNLOAD_MODE=full \
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --target pc --profile cpu --scope RAN1 --build-mode bounded \
  --data-kind tdoc --meeting RAN1:TSGR1_121 --min-company-tdocs 1 \
  --until bounded.meetings.urls \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

실패하면 실패 단계와 오류를 위 표에서 찾아 확인하고, 구축을 시작한 뒤의 재개는 8절을 따릅니다.
저장된 범위·상태·재개용 파일을 유지한 채 원인에 맞는 조치를 적용합니다.

문의할 때에는 사용한 명령에서 비밀번호·토큰을 제거하고, 선택 scope, Python/OS, 실패한 `단계@WG`,
그 단계의 오류와 실행 기록 경로를 전달합니다. `.env`, 계정 인증 파일, 원문 전체를 오류 메시지에
함께 붙이지 않습니다.
