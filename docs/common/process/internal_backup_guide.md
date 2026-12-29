# 개인 구축본의 DB 백업과 복원

자신의 PC나 할당받은 서버에서 원문부터 구축한 Neo4j·Qdrant를 백업하고 복구하는 안내입니다.
**쓰기 작업과 DB를 정상 중단한 같은 시점의 자료를 보관한 뒤, 새 빈 볼륨에 복원**합니다.
볼륨은 컨테이너를 다시 만들어도 DB 파일을 보존하는 Docker 저장소입니다.

**개인 백업은 본인의 장애 복구용입니다.** Neo4j 볼륨에는 기존 인증 정보도 들어 있으며,
원문을 대조하려면 같은 시점의 원문·파싱 결과·설정이 필요합니다. 동료에게는 배포 소스를 전달하세요.
동료는 PC나 할당받은 서버에서 [업무에 필요한 자료만 선택해 구축](internal_install_guide.md#bounded-examples)할 수 있습니다.

| 하려는 일 | 읽을 곳 |
|---|---|
| 지금 구축본을 백업하기 | [보관 항목](#1-무엇을-함께-보관하는가)부터 [압축·해시 확인](#4-볼륨을-압축하고-해시를-봉인한다)까지 순서대로 |
| 보관한 백업으로 복원 시험하기 | [공통 준비·기존 백업 선택](#2-docker와-백업-대상-확인) → [새 볼륨 복원](#5-새-빈-볼륨으로-복원한다) → [내용·질의 비교](#6-엔진을-기동한-뒤-내용과-실제-질의를-비교한다) |
| 시험을 마치고 운영으로 돌아가기 | [보관과 정리](#7-보관과-정리) |

유지보수 전용 Bash 터미널을 열고 자신의 구축 폴더에서 **같은 셸로 순서대로** 실행하세요.
2절에서 오류 시 셸을 종료하도록 설정합니다. 명령이 실패하면 원인을 해결한 뒤 새 터미널에서
대상과 경로를 다시 확인하세요. 2절에서 새 백업과 기존 백업 복원 중 필요한 경로를
선택합니다. 앞에서 지정한 값을 뒤의 복원 명령에서도 사용합니다.

```mermaid
flowchart TD
    A["쓰기 작업 종료<br/>내용 지표 저장·DB 정상 중단"] --> B["같은 시점의 DB·원문<br/>코드·설정·상태 보관"]
    B --> C["압축본 전체 읽기·해시 확인"]
    C --> D["새 빈 볼륨에 복원"]
    D --> E["기동 전: 파일·권한<br/>해시 대조"]
    E --> F["같은 DB 이미지로 기동"]
    F --> G["기동 후: 저장 지표와 대조<br/>원래 질의·CQ 확인"]
```

새 볼륨에 파일을 복사한 직후는 **복원 검증 전** 상태입니다.
그림의 기동 전·후 대조와 원래 CQ·사용 기능 검사를 마친 범위만 복구 완료로 기록합니다. 준비 과정에서는 독립 Docker의
작은 저장소로 이 절차를 실측했습니다. Unicode 속성의 노드 2개·관계 1개와, 새로 받은 고정
BGE-M3로 생성한 1024차원 벡터 3개를 사용했습니다. 자신의 전체 구축본은 아래 절차와
원래 CQ·사용 기능 검증으로 별도 확인하세요.

## 1. 무엇을 함께 보관하는가

| 보관 대상 | 이유 |
|---|---|
| Neo4j의 각 `/data` named volume, Qdrant `/qdrant/storage` named volume | 그래프·인증 저장소·벡터·payload·색인 설정 |
| 같은 시점의 자신의 원문·파싱 산출물·`ontology/input`, `ontology/output`, 파생 설정 | DB의 인용 경로와 구축 근거를 연결 |
| 자신의 scope·bootstrap state·단계별 실행 기록·모델 판본(revision)·추가 임베딩 프로필(JSON)·원래 CQ 결과 | 어떤 범위와 코드로 만들었는지 확인 |
| 소스 commit·개인 코드/스키마 변경·배포 파일 목록(manifest), 이미지 digest, 실행 사용자·볼륨 매핑 | 같은 실행 코드·저장 형식·권한·경로로 복원 |
| 자신의 `.env`와 승인 에이전트 인증을 위한 별도 보안 절차 | Neo4j 비밀번호와 회사 CLI 인증을 복구 |

아래 명령이 압축하는 대상은 **DB named volume(이름으로 관리하는 Docker 볼륨)**입니다.
원문과 프로젝트 파일도 같은 정지 시점에 별도로 보호하여 백업하세요.
추가 모델을 사용하면 `.env`의 `SPECTRA_EMBEDDING_CONFIG`가 가리키는 프로필 JSON도 함께
보관합니다. `logs/` 아래에 둔 프로필도 실행 설정이므로 임시 로그 정리 대상에서 제외하세요.
`.env`와 회사 인증 파일은 접근을 제한한 위치에 보관합니다.
공개 Git·배포 압축·감사 로그에는 포함하지 않습니다.

모델은 고정 revision과 파일 해시로 다시 받을 수 있습니다. Neo4j의 인증 저장소는 DB와 함께
복원되므로 원래 비밀번호를 보관하세요. 새 `NEO4J_AUTH` 값을 주어도 기존 비밀번호는 바뀌지
않습니다. 배포 manifest와 개인 확장 후의 실행 코드를 함께 보관하면 같은 코드로 복구할 수 있습니다.
개인 변경의 기록과 후속 배포 소스 병합은
[소스 갱신 안내](internal_update_guide.md#7-배포-소스-갱신과-개인-변경을-함께-유지하기)를 따릅니다.

<a id="2-내-docker와-대상부터-확인한다"></a>

## 2. Docker와 백업 대상 확인

WSL2의 Ubuntu Bash에서 자신의 구축 폴더로 이동하세요. 설치 때 사용한 Docker daemon
(컨테이너를 실행하는 Docker 서비스)을 선택하고, 출력의 이름·포트·볼륨을 확인합니다.
새 백업은 아래의 **RAN1 한 벌과 공용 Qdrant** 예시를 자신의 컨테이너에 맞춰 진행합니다.
다른 WG도 백업하려면 해당 Neo4j의 `/data` 볼륨에 반복하세요. 기존 백업을 복원할 때에는
공통 환경을 준비한 뒤 보관한 백업을 선택하는 경로를 따릅니다.
`PY`에는 설치 안내에서 지정한 Python의 절대 경로를 유지합니다. 새 터미널이라면 설치한
배포본의 가상환경 경로를 지정하세요. 소량 검증의 작업 소스에는 가상환경이 없으므로
그 폴더에서 실행할 때에도 원래 설치한 배포본의 Python을 사용합니다.

### 공통 환경과 검증 함수를 준비하세요

아래 공통 준비는 새 백업과 보관한 백업의 복원에 모두 사용합니다. 원본 컨테이너가 없는
PC에서도 실행할 수 있습니다. 자신의 배포 소스와 가상환경, 백업 당시의 설정·비밀번호를
먼저 준비하세요. 아래는 CPU 설치 예시이며 GPU 설치는 `.venv`를 사용합니다.

```bash
set -euo pipefail
PY="${PY:-$PWD/scripts/common/bootstrap/.venv-cpu/bin/python}"
if [[ "$PY" != /* || ! -x "$PY" ]]; then
  printf '중단: PY에 설치한 배포본의 가상환경 Python 절대 경로를 지정하세요.\n' >&2
  exit 1
fi
export PY
docker context show
docker info --format '{{.ID}}'
docker ps -a --format '{{.Names}}  {{.Status}}  {{.Ports}}'
TAR_IMAGE="$("$PY" -B - <<'PY'
import json
print(json.load(open('scripts/common/infra/images.lock.json'))['images']['neo4j']['reference'])
PY
)"
export TAR_IMAGE
if ! docker image inspect "$TAR_IMAGE" >/dev/null 2>&1; then
  docker pull "$TAR_IMAGE"
fi
docker image inspect "$TAR_IMAGE" --format '{{.Id}} {{json .RepoDigests}}'
umask 077
```

`TAR_IMAGE`는 `tar`·`sync`·디스크 조회 도구를 네트워크 없이 실행하는 파일 복사용 이미지입니다.
Docker에 고정 이미지가 없으면 공통 준비에서 먼저 내려받습니다. 사내망의 Docker 다운로드에는
[설치 안내의 프록시·인증서 설정](internal_install_guide.md#41-접속-대상과-프록시)을 적용합니다.
복원할 DB의 이미지는 6절에서 백업 당시 기록과 대조해 별도로 선택합니다.
`BACKUP_DIR`는 이 Docker daemon이 실행되는 컴퓨터에서도 같은 경로로 보여야 합니다.
원격 daemon이라면 bind 경로도 그 컴퓨터에 있어야 합니다. WSL2 로컬 경로와 격리
Docker 안의 `/work`·`/workspace` 경로를 구분하세요.

다음 함수를 **같은 셸에 한 번 정의**합니다. 세 모드는 같은 측정 코드를 사용합니다.
`record`는 백업 전 원본 지표를 저장하며, `compare`는 원본·복원본을 저장 지표와 대조하고,
`restored`는 원본에 접근하지 않고 복원본만 저장 지표와 대조합니다.
모든 측정은 그래프와 벡터를 순차 조회하므로 데이터 규모에 따라 시간이 걸립니다.

```bash
backup_validation() {
  PYTHONDONTWRITEBYTECODE=1 "$PY" -B - "$1" <<'PY'
import hashlib, json, os, pathlib, struct, subprocess, sys
from datetime import datetime, timezone
sys.path.insert(0, 'scripts/common')
from common.atomic_io import publish_text_set
from common.credentials import neo4j_auth
from neo4j import GraphDatabase, READ_ACCESS
from qdrant_client import QdrantClient


def feed(h, row):
    data = json.dumps(row, sort_keys=True, ensure_ascii=False,
                      default=lambda x: dict(type=type(x).__name__, value=str(x)),
                      allow_nan=False).encode()
    h.update(struct.pack('<Q', len(data)))
    h.update(data)


def measure(neo_uri, qdrant_url):
    result = {}
    with GraphDatabase.driver(neo_uri, auth=neo4j_auth()) as driver:
        with driver.session(default_access_mode=READ_ACCESS) as session:
            for label, query in [
                ('nodes', 'MATCH (n) RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS props ORDER BY id'),
                ('relations', 'MATCH (a)-[r]->(b) RETURN elementId(r) AS id, elementId(a) AS start, type(r) AS type, properties(r) AS props, elementId(b) AS end ORDER BY id')]:
                h = hashlib.sha256()
                count = 0
                for row in session.run(query):
                    values = row.data()
                    if label == 'nodes':
                        values['labels'] = sorted(values['labels'])
                    feed(h, values)
                    count += 1
                result[label] = dict(count=count, sha256=h.hexdigest())
    client = QdrantClient(url=qdrant_url, timeout=60)
    try:
        collections = {}
        for name in sorted(c.name for c in client.get_collections().collections):
            payload_hash, vector_hash = hashlib.sha256(), hashlib.sha256()
            count, offset = 0, None
            while True:
                points, offset = client.scroll(name, offset=offset, limit=256,
                                               with_payload=True, with_vectors=True)
                for point in points:
                    if not isinstance(point.vector, list) or any(isinstance(v, list) for v in point.vector):
                        raise SystemExit('별도 검증이 필요한 named/multi vector: ' + name)
                    feed(payload_hash, dict(id=point.id, payload=point.payload))
                    feed(vector_hash, dict(id=point.id, dimension=len(point.vector)))
                    vector_hash.update(struct.pack('<' + 'f' * len(point.vector), *point.vector))
                    count += 1
                if offset is None:
                    break
            collections[name] = dict(points=count, payload_sha256=payload_hash.hexdigest(),
                                     vector_float32_sha256=vector_hash.hexdigest(),
                                     config=client.get_collection(name).config.model_dump(mode='json'))
        result['collections'] = collections
    finally:
        client.close()
    return result


mode = sys.argv[1]
if mode not in ('record', 'compare', 'restored'):
    raise SystemExit('사용: backup_validation record|compare|restored')
root = pathlib.Path(os.environ['BACKUP_DIR'])
if not root.is_dir():
    raise SystemExit('기존 백업 폴더를 확인하세요')
metrics = root / 'content-metrics.json'
checksum = root / 'content-metrics.json.sha256'
if mode == 'record':
    if metrics.exists() or checksum.exists() or metrics.is_symlink() or checksum.is_symlink():
        raise SystemExit('이미 저장한 백업 지표는 덮어쓰지 않습니다. 새 백업 폴더를 사용하세요')
else:
    raw = metrics.read_bytes()
    parts = checksum.read_text().split()
    if (len(parts) != 2 or parts[1] != metrics.name
            or hashlib.sha256(raw).hexdigest() != parts[0]):
        raise SystemExit('백업 지표 SHA256 불일치')
    saved = json.loads(raw)
    if saved.get('format') != 1 or not isinstance(saved.get('measured'), dict):
        raise SystemExit('백업 지표 형식을 확인하세요')
    expected = saved['measured']

keys = []
if mode in ('record', 'compare'):
    keys += ['NEO_CONTAINER', 'QDRANT_CONTAINER']
if mode in ('compare', 'restored'):
    keys += ['RESTORE_NEO_CONTAINER', 'RESTORE_QDRANT_CONTAINER']
for key in keys:
    name = os.environ[key]
    row = json.loads(subprocess.check_output(['docker', 'inspect', name], text=True))[0]
    state = row['State']
    if not state['Running'] or state['Paused'] or state['Restarting']:
        raise SystemExit('측정 전에 DB 기동 상태를 확인하세요: ' + name)

if mode in ('record', 'compare'):
    original = measure(os.environ['SOURCE_NEO_URI'], os.environ['SOURCE_QDRANT_URL'])
    if mode == 'record':
        saved = dict(format=1, recorded_at=datetime.now(timezone.utc).isoformat(),
                     measured=original)
        text = json.dumps(saved, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + '\n'
        digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
        publish_text_set([(metrics, text), (checksum, digest + '  ' + metrics.name + '\n')])
        for path in (metrics, checksum):
            with path.open('rb') as stream:
                os.fsync(stream.fileno())
        fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        print('백업 전 내용 지표 저장 완료:', metrics)
        raise SystemExit(0)
    if original != expected:
        raise SystemExit('원본이 백업 전 지표와 다릅니다. 백업 시점의 복원본만 검증하려면 restored 모드를 사용하세요')

restored = measure(os.environ['RESTORED_NEO_URI'], os.environ['RESTORED_QDRANT_URL'])
if restored != expected:
    raise SystemExit('복원본의 실제 내용/컬렉션 설정이 백업 전 지표와 다릅니다')
print(json.dumps(dict(result='equal', mode=mode, measured=restored), ensure_ascii=False, indent=2))
PY
}
```

### 새 백업을 만들 때: 원본과 새 보관 폴더를 지정하세요

다음은 원본 RAN1 한 벌과 공용 Qdrant의 예시입니다. 실제 컨테이너 이름을 확인하세요.

```bash
export NEO_CONTAINER=neo4j-tdoc
export QDRANT_CONTAINER=qdrant
NEO_VOLUME="$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$NEO_CONTAINER")"
QDRANT_VOLUME="$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/qdrant/storage"}}{{.Name}}{{end}}{{end}}' "$QDRANT_CONTAINER")"
export NEO_VOLUME QDRANT_VOLUME
if [[ -z "$NEO_VOLUME" || -z "$QDRANT_VOLUME" ]]; then
  printf '중단: 두 DB에 named volume이 연결되어 있는지 확인하세요.\n' >&2
  exit 1
fi
printf 'Neo4j volume: %s\nQdrant volume: %s\n' "$NEO_VOLUME" "$QDRANT_VOLUME"
mkdir -p "$HOME/spectra-personal-backups"
BACKUP_DIR="$(mktemp -d "$HOME/spectra-personal-backups/db.XXXXXXXX")"
export BACKUP_DIR
printf 'Backup directory: %s\n' "$BACKUP_DIR"
```

**대상 확인:** 두 볼륨 이름이 출력되는지 확인하세요. 값이 비었다면 실제 mount가 named
volume인지 확인한 뒤 진행합니다. 이 절차는 자신의 서비스에만 적용하세요.

### 보관한 백업을 복원할 때: 기존 보관 폴더를 지정하세요

이 경로에서는 새 백업 폴더를 만들거나 원본 컨테이너를 조회하지 않습니다. 아래 경로를
실제 백업 폴더로 바꾸고, **바로 5절로 이동**하세요. 3~4절은 새 백업을 만드는 절차입니다.

```bash
export BACKUP_DIR=/실제/백업/폴더
if [[ ! -d "$BACKUP_DIR" ]]; then
  printf '중단: 보관한 백업 폴더를 지정하세요.\n' >&2
  exit 1
fi
```

### 백업 파일을 둘 공간을 확인하세요

다음 명령으로 원본 두 볼륨의 파일 크기와 백업 경로의 여유 공간을 확인합니다. 첫 두 줄은
각 볼륨의 파일 크기(KiB)이고, 마지막 표는 백업 경로의 파일시스템입니다.

```bash
for volume in "$NEO_VOLUME" "$QDRANT_VOLUME"; do
  docker run --rm --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/data,volume-nocopy,readonly" \
    --entrypoint du "$TAR_IMAGE" -sk --apparent-size /data
done
df -Pk "$BACKUP_DIR"
```

**두 볼륨의 합계보다 충분히 큰 여유 공간을 확보한 뒤 진행하세요.** 압축률을 가정해서
작은 공간에 백업하지 않습니다. 압축 파일의 헤더와 파일시스템 사용량에도 공간이 필요하며,
원문·설정의 별도 백업과 같은 디스크를 쓰면 그 용량도 합산합니다. 여유가 부족하면 다른
백업 경로를 선택하세요. 공간 부족으로 중단된 압축본은 완성된 백업으로 사용하지 않습니다.

### 쓰기를 멈추고 백업 전 내용 지표를 저장하세요

수집·적재·질문 실행과 예약 작업을 모두 멈추세요. 공용 Qdrant를 사용하는 다른 WG 작업도
함께 멈춥니다. DB는 읽기 가능한 상태로 두고 다음 명령으로 현재 내용 지표를 저장합니다.
다른 WG는 `SOURCE_NEO_URI`에 해당 WG의 포트를 지정하세요.

```bash
export SOURCE_NEO_URI=bolt://127.0.0.1:7687
export SOURCE_QDRANT_URL=http://127.0.0.1:6333
backup_validation record
```

`백업 전 내용 지표 저장 완료`를 확인한 뒤 **쓰기 중단을 유지한 채 3~4절을 진행**하세요.
`content-metrics.json`과 `.sha256`에는 노드·관계 및 컬렉션별 payload·벡터·설정의 지표가
담깁니다. 원문이나 개별 벡터를 복제하는 파일은 아니며, 백업 시점의 내용 대조에 필요합니다.
이 두 파일을 DB 압축본·`storage-identity.json`과 함께 별도로 보관하세요.

<a id="3-정상-중단과-신원을-기록한다"></a>

## 3. 정상 중단과 식별정보 기록

적재·갱신 작업을 마친 뒤 DB 로그에서 현재 작업과 종료에 영향을 줄 오류를 먼저 확인하세요.
Neo4j는 큰 그래프나 트랜잭션 처리 상태에 따라 종료에 60초 이상 걸릴 수 있습니다.
아래 `STOP_TIMEOUT_SECONDS`는 이전에 측정한 정상 종료 시간과 여유를 고려해 늘릴 수 있습니다.
유예가 끝나 강제 종료되면 그 상태에서 백업을 진행하지 않고, DB를 정상 기동·종료한 뒤 다시 확인합니다.

```bash
STOP_TIMEOUT_SECONDS=60
docker logs --tail 40 "$NEO_CONTAINER"
docker logs --tail 40 "$QDRANT_CONTAINER"
docker stop -t "$STOP_TIMEOUT_SECONDS" "$NEO_CONTAINER" "$QDRANT_CONTAINER"
PYTHONDONTWRITEBYTECODE=1 python3 -B - <<'PY'
import json, os, pathlib, re, subprocess

def docker(*args):
    return subprocess.check_output(['docker', *args], text=True)

records = []
for env_name, target in [('NEO_CONTAINER', '/data'), ('QDRANT_CONTAINER', '/qdrant/storage')]:
    name = os.environ[env_name]
    obj = json.loads(docker('inspect', name))[0]
    state = obj['State']
    if state['Running'] or state['Paused'] or state['Restarting']:
        raise SystemExit('정상 중단을 확인하지 못했습니다: ' + name)
    clean_exit = state['ExitCode'] == 0
    if env_name == 'QDRANT_CONTAINER' and state['ExitCode'] == 143 and not state.get('OOMKilled'):
        started = state.get('StartedAt')
        if started and not started.startswith('0001-'):
            shutdown_logs = subprocess.check_output(
                ['docker', 'logs', '--since', started, '--tail', '40', name],
                text=True, stderr=subprocess.STDOUT)
            clean_exit = any(re.search(
                r'(?:^|:\s+)SIGTERM received; starting graceful shutdown$',
                re.sub(r'\x1b\[[0-9;]*m', '', line).strip())
                for line in shutdown_logs.splitlines())
    if state.get('OOMKilled') or not clean_exit:
        raise SystemExit('종료 코드·DB 로그를 확인하고 정상 종료한 뒤 다시 진행하세요: ' + name)
    mount = [m for m in obj['Mounts'] if m['Destination'] == target]
    if len(mount) != 1 or mount[0]['Type'] != 'volume':
        raise SystemExit('named volume 한 개가 필요합니다: ' + name)
    volume = mount[0]['Name']
    active = docker('ps', '--filter', 'volume=' + volume, '--format', '{{.Names}}').strip()
    if active:
        raise SystemExit('다른 실행 컨테이너가 볼륨을 사용합니다: ' + active)
    image = json.loads(docker('image', 'inspect', obj['Image']))[0]
    records.append(dict(container=name, volume=volume, target=target,
                        image_reference=obj['Config']['Image'], image_id=obj['Image'],
                        repo_digests=image.get('RepoDigests', []),
                        configured_user=obj['Config'].get('User', ''),
                        stopped_exit_code=state['ExitCode']))
path = pathlib.Path(os.environ['BACKUP_DIR']) / 'storage-identity.json'
path.write_text(json.dumps(dict(daemon_id=docker('info', '--format', '{{.ID}}').strip(),
                               volumes=records), ensure_ascii=False, indent=2) + '\n')
path.chmod(0o600)
print('중단 상태·이미지·사용자·볼륨 기록 완료')
PY
```

**결과 확인:** `중단 상태·이미지·사용자·볼륨 기록 완료` 메시지와 `storage-identity.json`을
확인하세요. 이 기록에는 이미지·사용자·저장 경로가 들어갑니다. 인증 값이 담긴
`docker inspect` 전체나 `Config.Env`는 기록하지 않습니다.

Neo4j는 종료 코드 0을 확인합니다. Qdrant의 종료 코드 143은 현재 실행의 `StartedAt` 이후
마지막 40줄에 `SIGTERM received; starting graceful shutdown` 메시지가 있고, 중지 상태와 OOM 여부
검사를 통과할 때 정상 SIGTERM 종료로 확인합니다. 실제 종료 코드는 기록에 그대로 남깁니다.
그 밖의 종료 코드는 DB 로그에서 원인을 확인하고 정상 종료한 뒤 진행하세요.
DB를 정상 중단한 뒤 저장 파일을 보관하는 방식을 **콜드 백업**이라고 합니다.
중단 도중 강제 종료가 발생했다면 그 상태를 기록하고 정상 종료를 확인해야 합니다.

<a id="4-볼륨을-압축하고-해시를-봉인한다"></a>

## 4. 볼륨 압축과 해시 확인

같은 셸에서 다음 함수를 정의하세요. 임시 컨테이너는 root 권한으로 압축본(archive)을 만들며,
원래 파일 소유자 번호(UID/GID)와 접근 권한(mode)을 보존합니다. 압축본을 만든 사용자와
DB를 실행할 사용자는 구분해서 기록하고, 복원 시에도 파일 소유권을 유지하세요.

`volume-nocopy`는 이미지의 기본 `/data` 내용이 빈 볼륨에 자동으로 복사되는 것을 막습니다.
Qdrant 복원 볼륨에 Neo4j 디렉터리가 섞이지 않도록 모든 임시 mount에서 이 옵션을 유지하세요.
복원한 파일에 임의로 `chown -R`을 적용하지 않습니다.

```bash
backup_volume() {
  local volume="$1" label="$2"
  local active
  active="$(docker ps --filter "volume=$volume" --format '{{.Names}}')" || return 1
  test -z "$active" || return 1
  docker run --rm --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/data,volume-nocopy" \
    --entrypoint sync "$TAR_IMAGE" -f /data || return 1
  docker run --rm --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/data,volume-nocopy,readonly" \
    --mount "type=bind,src=$BACKUP_DIR,dst=/backup" \
    --entrypoint tar "$TAR_IMAGE" --numeric-owner \
    -czpf "/backup/$label.tar.gz" -C /data . || return 1
}
backup_volume "$NEO_VOLUME" neo4j
backup_volume "$QDRANT_VOLUME" qdrant
PYTHONDONTWRITEBYTECODE=1 python3 -B - <<'PY'
import hashlib, os, pathlib, tarfile
root = pathlib.Path(os.environ['BACKUP_DIR'])
for label in ('neo4j', 'qdrant'):
    path = root / (label + '.tar.gz')
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
        os.fsync(stream.fileno())
    with tarfile.open(path, 'r:gz') as archive:
        for member in archive:
            if member.isfile():
                with archive.extractfile(member) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        pass
    sidecar = root / (path.name + '.sha256')
    with sidecar.open('x') as stream:
        stream.write(digest.hexdigest() + '  ' + path.name + '\n')
        stream.flush()
        os.fsync(stream.fileno())
fd = os.open(root, os.O_RDONLY)
os.fsync(fd)
os.close(fd)
print('두 archive 전체 읽기·SHA256·fsync 완료')
PY
(cd "$BACKUP_DIR" && sha256sum --strict -c neo4j.tar.gz.sha256 qdrant.tar.gz.sha256)
```

**결과 확인:** 해시 검사에서 `OK` 두 개가 나오면 압축본, `.sha256` 보조 파일(sidecar),
`storage-identity.json`과 백업 전 `content-metrics.json`·`.sha256`을 별도 보관 위치에 함께 복사하세요. 이때 [1절](#1-무엇을-함께-보관하는가)의
원문·설정·상태·실행 코드도 같은 시점으로 보관했는지 확인합니다.
이 단계는 압축본 생성과 파일 무결성 검사를 마친 **복원 시험 전** 상태입니다. 새 볼륨에 복원한 뒤
[6절](#6-엔진을-기동한-뒤-내용과-실제-질의를-비교한다)의 내용·실제 질의 비교까지 통과한 범위를 복원 검증 완료로 기록합니다.

SHA256은 파일 손상을 확인하는 값입니다. 압축본과 해시 파일을 함께 교체하는 경우까지
식별하려면 접근을 제한한 별도 위치의 해시와 대조해야 합니다. 개인 데이터와 인증 저장소가
담기므로 회사의 보관·암호화·접근 정책을 적용하세요.

원래 작업을 재개할 때는 `docker start "$NEO_CONTAINER" "$QDRANT_CONTAINER"`를 사용합니다.
다음 복원 시험은 새 볼륨에서 진행하세요. [6절](#6-엔진을-기동한-뒤-내용과-실제-질의를-비교한다)의
원본·복원본 비교를 수행할 때에는 양쪽의 쓰기를 다시 멈추세요. 원본이 갱신되었거나 없으면
`backup_validation restored`로 백업 전 지표와 복원본만 대조합니다.

<a id="5-새-빈-볼륨으로-복원한다"></a>

## 5. 새 빈 볼륨에 복원

먼저 압축본의 해시와 내부 경로·링크 유형을 검사하세요. 검사가 통과한 뒤 새 빈 볼륨을 만듭니다.
예제 이름의 볼륨이 이미 있으면 명령이 중단됩니다. 기존 볼륨을 보존하고 다른 새 이름을 고르세요.

```bash
export RESTORE_NEO_VOLUME=spectra-personal-restore-neo4j-data
export RESTORE_QDRANT_VOLUME=spectra-personal-restore-qdrant-data
PYTHONDONTWRITEBYTECODE=1 python3 -B - <<'PY'
import hashlib, os, pathlib, subprocess, tarfile
root = pathlib.Path(os.environ['BACKUP_DIR'])
for label in ('neo4j', 'qdrant'):
    path = root / (label + '.tar.gz')
    expected = (root / (path.name + '.sha256')).read_text().split()[0]
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise SystemExit('archive SHA256 불일치: ' + label)
    with tarfile.open(path, 'r:gz') as archive:
        for member in archive:
            name = pathlib.PurePosixPath(member.name)
            link = pathlib.PurePosixPath(member.linkname)
            if name.is_absolute() or '..' in name.parts or member.isdev() or member.isfifo():
                raise SystemExit('허용되지 않은 archive 경로/유형')
            if (member.issym() or member.islnk()) and (link.is_absolute() or '..' in link.parts):
                raise SystemExit('archive 밖을 가리키는 link')
            if member.isfile():
                with archive.extractfile(member) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        pass
existing = set(subprocess.check_output(['docker', 'volume', 'ls', '--format', '{{.Name}}'],
                                       text=True).splitlines())
for env_name in ('RESTORE_NEO_VOLUME', 'RESTORE_QDRANT_VOLUME'):
    name = os.environ[env_name]
    if not name or name in existing:
        raise SystemExit('이미 있는 볼륨에는 복원하지 않습니다: ' + name)
if os.environ['RESTORE_NEO_VOLUME'] == os.environ['RESTORE_QDRANT_VOLUME']:
    raise SystemExit('Neo4j와 Qdrant에는 서로 다른 새 볼륨 이름이 필요합니다')
print('archive 검증 완료, 두 대상 이름 모두 새 이름')
PY
```

`archive 검증 완료, 두 대상 이름 모두 새 이름`이 출력되면 아래 복원을 실행하세요.
자신의 유지보수 시간에 수행하고, 같은 이름을 다른 작업이 동시에 사용하지 않는지 확인합니다.

### 새 볼륨을 만들기 전에 복원 공간을 확인하세요

아래 첫 출력은 두 압축본에 담긴 일반 파일 크기의 합계(KiB)이며, 이어지는 표는 Docker
컨테이너의 루트 파일시스템 여유 공간입니다. 이 표는 예비 확인용이며, 실제 복원 볼륨의
여유 공간은 아래 복원 함수가 압축을 풀기 직전에 다시 검사합니다.
압축본 크기 대신 **압축을 푼 크기**로 판단하세요.
이 안내는 기본 `local` 드라이버로 새 볼륨을 만드는 경우를 다룹니다. 별도 볼륨 드라이버나
다른 저장 장치를 지정했다면 그 대상 장치의 여유 공간을 따로 확인합니다.

```bash
python3 -B - <<'PY'
import os, pathlib, tarfile
root = pathlib.Path(os.environ['BACKUP_DIR'])
total = 0
for label in ('neo4j', 'qdrant'):
    with tarfile.open(root / (label + '.tar.gz'), 'r:gz') as archive:
        total += sum(member.size for member in archive if member.isfile())
print('복원할 일반 파일 합계(KiB):', (total + 1023) // 1024)
PY
docker run --rm --network none --entrypoint df "$TAR_IMAGE" -Pk /
```

**파일 합계에 디렉터리·파일시스템 사용량과 DB 기동 후 증가분을 더한 공간을 확보한 뒤
복원하세요.** 원본 DB·백업 압축본과 같은 장치를 사용하면 이미 사용 중인 공간도 고려합니다.
Docker Desktop은 Windows 가상 디스크의 한도와 호스트 디스크의 여유를 함께 확인하세요.
WSL 안의 `df` 결과만으로 Docker 저장 공간을 판단하지 않습니다.

```bash
restore_volume() {
  local volume="$1" label="$2"
  (cd "$BACKUP_DIR" && sha256sum --strict -c "$label.tar.gz.sha256") || return 1
  local existing
  existing="$(docker volume ls --format '{{.Name}}')" || return 1
  if [[ -z "$volume" ]] || [[ $'\n'"$existing"$'\n' == *$'\n'"$volume"$'\n'* ]]; then
    printf '중단: 기존 볼륨 또는 빈 볼륨 이름입니다.\n' >&2
    return 1
  fi
  docker volume create "$volume" >/dev/null || return 1
  local entries
  entries="$(docker run --rm --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/data,volume-nocopy" \
    --entrypoint find "$TAR_IMAGE" /data -mindepth 1 -print -quit)" || return 1
  test -z "$entries" || return 1
  local space
  space="$(docker run --rm --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/data,volume-nocopy,readonly" \
    --entrypoint df "$TAR_IMAGE" -Pk /data)" || return 1
  RESTORE_SPACE="$space" RESTORE_LABEL="$label" python3 -B - <<'PY' || return 1
import os, pathlib, tarfile
rows = os.environ['RESTORE_SPACE'].strip().splitlines()
if len(rows) != 2:
    raise SystemExit('복원 대상의 여유 공간 출력을 확인하세요')
available = int(rows[1].split()[3]) * 1024
path = pathlib.Path(os.environ['BACKUP_DIR']) / (os.environ['RESTORE_LABEL'] + '.tar.gz')
with tarfile.open(path, 'r:gz') as archive:
    required = sum(member.size for member in archive if member.isfile())
if available <= required:
    raise SystemExit('중단: 복원 대상 볼륨의 여유 공간이 파일 합계보다 작거나 같습니다')
print('복원 대상 공간 확인(바이트):', 'available=', available, 'files=', required)
PY
  docker run --rm --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/data,volume-nocopy" \
    --mount "type=bind,src=$BACKUP_DIR,dst=/backup,readonly" \
    --entrypoint tar "$TAR_IMAGE" --numeric-owner --same-owner \
    -xzpf "/backup/$label.tar.gz" -C /data || return 1
  docker run --rm --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/data,volume-nocopy" \
    --entrypoint sync "$TAR_IMAGE" -f /data
}
restore_volume "$RESTORE_NEO_VOLUME" neo4j
restore_volume "$RESTORE_QDRANT_VOLUME" qdrant
```

복원 중 오류가 나면 원인을 확인하고 **다른 새 볼륨 이름**으로 다시 시작하세요. 실패한 볼륨은
미완료로 보관하며 DB에 연결하지 않습니다.

### DB를 시작하기 전에 파일을 대조하세요

다음 검사는 압축본과 복원 볼륨을 읽어 경로·유형·숫자 UID/GID·mode·파일 크기·파일 SHA256의
정렬된 목록을 비교합니다. DB를 시작하면 트랜잭션 로그나 잠금 파일이 바뀔 수 있으므로
반드시 **기동 전에** 수행하세요. 복원 볼륨은 읽기 전용으로 연결합니다.

**결과 확인:** `neo4j 파일 대조 OK`와 `qdrant 파일 대조 OK`를 확인한 뒤 DB를 시작하세요.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B - <<'PY'
import hashlib, json, os, pathlib, subprocess, tarfile

def inventory(archive):
    rows = []
    for member in archive:
        row = dict(path=str(pathlib.PurePosixPath(member.name)), mode=member.mode,
                   uid=member.uid, gid=member.gid)
        if member.isdir():
            row['kind'] = 'directory'
        elif member.issym():
            row.update(kind='symlink', target=member.linkname)
        elif member.isfile():
            digest = hashlib.sha256()
            with archive.extractfile(member) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            row.update(kind='file', bytes=member.size, sha256=digest.hexdigest())
        else:
            raise SystemExit('대조하지 않은 archive 유형: ' + member.name)
        rows.append(row)
    return sorted(rows, key=lambda row: row['path'])

root = pathlib.Path(os.environ['BACKUP_DIR'])
for label, env_name in [('neo4j', 'RESTORE_NEO_VOLUME'), ('qdrant', 'RESTORE_QDRANT_VOLUME')]:
    with tarfile.open(root / (label + '.tar.gz'), 'r:gz') as archive:
        expected = inventory(archive)
    cmd = ['docker', 'run', '--rm', '--network', 'none', '--user', '0:0',
           '--mount', 'type=volume,src=' + os.environ[env_name] + ',dst=/data,volume-nocopy,readonly',
           '--entrypoint', 'tar', os.environ['TAR_IMAGE'],
           '--numeric-owner', '-cpf', '-', '-C', '/data', '.']
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=process.stdout, mode='r|') as archive:
            actual = inventory(archive)
    finally:
        process.stdout.close()
    if process.wait() != 0 or actual != expected:
        raise SystemExit(label + ' 복원 파일/소유자/mode/SHA 불일치')
    digest = hashlib.sha256(json.dumps(actual, sort_keys=True).encode()).hexdigest()
    print(label + ' 파일 대조 OK: ' + digest)
PY
```

검사하지 않은 하드 링크·장치 파일 등 특수 유형이 나오면 이 일반 파일 절차의 지원 범위를
벗어난 것으로 보고 중단합니다. 원래 압축본을 변경하거나 해당 항목을 건너뛰어 성공 처리하지
않습니다.

<a id="6-엔진을-기동한-뒤-내용과-실제-질의를-비교한다"></a>

## 6. 기동 후 내용과 실제 질의 비교

### 백업 당시 이미지와 사용자로 시작하세요

복원 점검용 인스턴스에는 **백업 당시와 같은 이미지 digest**, 기록한 사용자와 복원 볼륨을
연결하세요. digest는 특정 이미지 내용을 가리키는 식별정보입니다. Neo4j에는 원래 비밀번호로
접속합니다.

아래 명령은 `storage-identity.json`의 `image_id`와 `repo_digests`로 로컬 이미지를 찾고,
실제 이미지 ID가 백업 기록과 같은지 검사합니다. 기록된 이미지가 없다면 회사 CA 정책에 따라
당시 digest의 이미지를 먼저 준비하세요. `TAR_IMAGE`는 파일 복사용이며, 복원 DB는 별도의
`RESTORE_NEO_IMAGE`·`RESTORE_QDRANT_IMAGE`로 시작합니다. DB 판본 변경은 복구 확인 후
별도 작업으로 진행하세요.

원래 서비스가 실행 중이라면 별도 이름과 `127.0.0.1`의 다른 포트를 배정합니다. 일반 bridge의
loopback publish를 사용하고 `NetworkSettings.Ports`와 실제 접속을 확인하세요.
Docker `--internal` network에서는 port publish가 비활성화될 수 있습니다.

다음은 원본 RAN1과 나란히 띄우는 **복원 점검용** 예시입니다. 다른 프로그램이 이 포트를
사용하지 않는 개인 환경에서 실행하세요. 이미지와 사용자 값은 위에서 기록한 식별정보에서 확인하고,
각 이름이 이미 존재하면 새 이름을 사용합니다. 이 예시는 저장소 읽기 시험용으로 작은 메모리를
설정하며 정식 전체 구축의 권장 메모리 값은 아닙니다.

```bash
export RESTORE_NETWORK=spectra-personal-restore-network
export RESTORE_NEO_CONTAINER=spectra-personal-restore-neo4j
export RESTORE_QDRANT_CONTAINER=spectra-personal-restore-qdrant
RESTORE_NEO_USER="$(python3 -B - <<'PY'
import json, os
rows = json.load(open(os.environ['BACKUP_DIR'] + '/storage-identity.json'))['volumes']
print(next(row['configured_user'] or '0:0' for row in rows if row['target'] == '/data'))
PY
)"
RESTORE_QDRANT_USER="$(python3 -B - <<'PY'
import json, os
rows = json.load(open(os.environ['BACKUP_DIR'] + '/storage-identity.json'))['volumes']
print(next(row['configured_user'] or '0:0' for row in rows if row['target'] == '/qdrant/storage'))
PY
)"
export RESTORE_NEO_USER RESTORE_QDRANT_USER
restore_image() {
  RESTORE_IMAGE_TARGET="$1" python3 -B - <<'PY'
import json, os, re, subprocess
rows = json.load(open(os.environ['BACKUP_DIR'] + '/storage-identity.json'))['volumes']
matching = [row for row in rows if row['target'] == os.environ['RESTORE_IMAGE_TARGET']]
if len(matching) != 1:
    raise SystemExit('백업 대상의 이미지 기록 한 개가 필요합니다')
row = matching[0]
expected = row['image_id']
if not isinstance(expected, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', expected):
    raise SystemExit('백업 이미지 ID 형식이 다릅니다')
candidates = [expected] + [value for value in row.get('repo_digests', [])
                           if isinstance(value, str) and re.fullmatch(r'.+@sha256:[0-9a-f]{64}', value)]
for candidate in dict.fromkeys(candidates):
    result = subprocess.run(['docker', 'image', 'inspect', candidate],
                            capture_output=True, text=True)
    if result.returncode:
        continue
    actual = json.loads(result.stdout)
    if len(actual) != 1 or actual[0].get('Id') != expected:
        raise SystemExit('로컬 이미지 ID가 백업 당시 기록과 다릅니다')
    print(expected)
    break
else:
    raise SystemExit('백업 당시 이미지가 필요합니다. 기록된 repo_digests를 확인해 먼저 준비하세요')
PY
}
RESTORE_NEO_IMAGE="$(restore_image /data)" || exit 1
RESTORE_QDRANT_IMAGE="$(restore_image /qdrant/storage)" || exit 1
export RESTORE_NEO_IMAGE RESTORE_QDRANT_IMAGE
(
RESTORE_AUTH_FILE="$(mktemp)"
trap 'rm -f -- "$RESTORE_AUTH_FILE"' EXIT
export RESTORE_AUTH_FILE
PYTHONDONTWRITEBYTECODE=1 python3 -B - <<'PY'
import os, pathlib, sys
sys.path.insert(0, 'scripts/common')
from common.credentials import neo4j_password
value = neo4j_password()
if '\n' in value or '\r' in value:
    raise SystemExit('env-file에서 표현할 수 없는 비밀번호')
path = pathlib.Path(os.environ['RESTORE_AUTH_FILE'])
path.chmod(0o600)
path.write_text('NEO4J_AUTH=neo4j/' + value + '\n')
PY
docker network create "$RESTORE_NETWORK"
docker run -d --name "$RESTORE_NEO_CONTAINER" --network "$RESTORE_NETWORK" \
  --user "$RESTORE_NEO_USER" --env-file "$RESTORE_AUTH_FILE" \
  -p 127.0.0.1:17688:7687 -p 127.0.0.1:17475:7474 \
  -e NEO4J_server_memory_heap_initial__size=256m \
  -e NEO4J_server_memory_heap_max__size=256m \
  -e NEO4J_server_memory_pagecache_size=128m \
  --mount "type=volume,src=$RESTORE_NEO_VOLUME,dst=/data,volume-nocopy" "$RESTORE_NEO_IMAGE"
)
docker run -d --name "$RESTORE_QDRANT_CONTAINER" --network "$RESTORE_NETWORK" \
  --user "$RESTORE_QDRANT_USER" -p 127.0.0.1:16334:6333 \
  --mount "type=volume,src=$RESTORE_QDRANT_VOLUME,dst=/qdrant/storage,volume-nocopy" "$RESTORE_QDRANT_IMAGE"
RESTORE_QDRANT_READY_SECONDS=60
restore_qdrant_deadline=$((SECONDS + RESTORE_QDRANT_READY_SECONDS))
until curl --noproxy localhost,127.0.0.1 --fail --silent --output /dev/null \
  --connect-timeout 2 --max-time 2 http://127.0.0.1:16334/readyz; do
  if (( SECONDS >= restore_qdrant_deadline )); then
    printf '중단: 복원 Qdrant가 %s초 안에 준비되지 않았습니다.\n' \
      "$RESTORE_QDRANT_READY_SECONDS" >&2
    docker inspect --format 'status={{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}}' \
      "$RESTORE_QDRANT_CONTAINER" >&2 || true
    printf '해당 컨테이너의 로그를 로컬에서 확인하세요: docker logs --tail 40 %s\n' \
      "$RESTORE_QDRANT_CONTAINER" >&2
    exit 1
  fi
  sleep 1
done
curl --noproxy localhost,127.0.0.1 --fail --silent --show-error \
  --connect-timeout 2 --max-time 10 http://127.0.0.1:16334/collections
```

Qdrant는 소량 검증 실행기와 같은 60초 대기 예산으로 `/readyz`를 확인합니다. 개별 요청은
2초로 제한하므로 제한 시점의 요청·대기 간격만큼 종료가 늦어질 수 있습니다. 큰 백업을 복원할
때는 이전에 측정한 기동 시간을 기준으로 `RESTORE_QDRANT_READY_SECONDS`를 늘리세요. 제한을
넘으면 해당 컨테이너의 상태·종료 코드·OOM 여부만 출력하고 셸을 중단합니다. 로그는 로컬에서
확인하고, 공유할 때 인증 값과 개인 자료를 제거합니다.

Neo4j도 시작 시간이 필요합니다. 기동 실패 시 해당 점검 컨테이너의 로그를 확인하고 원인을
해결합니다. 비밀번호는 임시 권한 `0600` env-file로 전달하며, Neo4j 기동 명령이 끝나면 파일을 지웁니다.
Docker 컨테이너 설정에도 이 값이 들어 있으므로
전체 `docker inspect` 결과를 공유하지 않습니다.

### 백업 전 내용 지표와 복원본을 대조하세요

측정 직전에 복원본의 쓰기 작업이 멈췄는지 확인하세요. 컨테이너 실행 상태는 위 공통 함수가
검사하지만, 쓰기 중단 여부는 작업 담당자가 별도로 확인해야 합니다. DB가 질의에 응답할
때까지 기다린 뒤 같은 셸에서 아래 접속 주소를 지정합니다.

```bash
export RESTORED_NEO_URI=bolt://127.0.0.1:17688
export RESTORED_QDRANT_URL=http://127.0.0.1:16334
```

**원본을 함께 보관했고 백업 이후 내용이 그대로라면** 원본과 복원본을 모두 백업 전 지표와
대조합니다. 복원에 사용한 Bash 세션에서 비교를 이어갑니다. 새 셸을 열었다면 2절의 공통 설정을 다시 적용해
`backup_validation` 함수와 `BACKUP_DIR`를 준비하고, 이미 생성한 복원 컨테이너의 이름과 주소를 다시 지정합니다.
아래에서는 원본 컨테이너의 이름과 주소를 별도로 지정합니다.

```bash
export NEO_CONTAINER=neo4j-tdoc
export QDRANT_CONTAINER=qdrant
export SOURCE_NEO_URI=bolt://127.0.0.1:7687
export SOURCE_QDRANT_URL=http://127.0.0.1:6333
```

원본·복원본을 함께 띄울 메모리 여유를 먼저 확인하세요. 원본이 중단 상태라면 확인한 이름으로
`docker start "$NEO_CONTAINER" "$QDRANT_CONTAINER"`를 실행합니다. 양쪽의 적재·갱신·질문 실행과
예약 작업을 멈춘 뒤 아래 명령으로 대조합니다.

```bash
backup_validation compare
```

**원본 PC·볼륨을 잃었거나 원본이 백업 이후 갱신되었다면** 다음 명령으로 복원본만 대조합니다.
이 모드는 원본 컨테이너·주소·파일에 접근하지 않습니다. 2절 공통 함수를 정의하고
`BACKUP_DIR`와 복원 컨테이너·주소를 지정한 상태에서 실행하세요.

```bash
backup_validation restored
```

두 경로 모두 `result: equal`과 해당 `mode`가 출력되면 백업 전 지표와의 내용 대조를 마친
상태입니다. 이름·설정이 다른 컬렉션, 누락된 노드·관계·point, 다른 payload·벡터는 불일치로
거절합니다. 이 명령은 모든 항목을 순차 조회하므로 데이터 규모에 맞는 읽기 시간이 필요합니다.

> `content-metrics.json`과 `.sha256`이 없는 이전 백업은 이 대조의 기대값이 없습니다.
> 원본이 남아 있으면 쓰기를 멈추고 새 백업을 만드세요. 원본이 없다면 5절의 파일·소유권
> 대조와 원래 질의·CQ를 확인하고, 백업 전 지표와의 내용 대조 여부는 별도로 기록합니다.
> 복원본에서 새 기대값을 만들어 같은 복원본과 비교하지 않습니다.

### 확인한 복원본을 운영에 연결하세요

정식 복구에서는 원래 [Neo4j 프로비저너](../../../scripts/common/infra/provision_neo4j_instance.py)와
[Qdrant 구성](../../../scripts/common/infra/qdrant/docker-compose.yml)을 기준으로 복원 볼륨의
연결을 검토하세요. import mount, APOC·권한·포트·사용자·비밀번호를 유지해야 합니다.
위 점검 컨테이너에는 실제 운영에 필요한 모든 설정을 넣지 않았으므로 이 검토를 먼저 수행하세요.

복원 DB는 위 절차로 확인한 뒤 운영에 연결합니다. `install.sh`를 통한 최초 구축은 빈 DB에서 시작합니다.
bootstrap을 재개하려면 같은 시점의 원문·산출물·scope·state가 필요하며, 원래 실행 식별정보
(fingerprint)와 CQ 검사도 통과해야 합니다.

복구 완료 기록에는 다음을 포함합니다.

- 백업 전 지표의 SHA256과 비교 모드(`compare` 또는 `restored`), 노드·관계 수, label/type·속성의 정렬된 SHA256.
- Qdrant 컬렉션 이름·설정·point 수, 모든 point ID·payload·전체 벡터의 SHA256.
- 벡터는 JSON 반올림 대신 정해진 순서의 float32 바이트로 비교한 값.
- 원래 읽기 질의와 같은 질의의 결과, 필요한 실제 CQ·건강 점검 결과.
- 실제 사용한 이미지 ID/digest, 모델 revision, scope, 사용자·볼륨 매핑과 복원 기록.

작은 저장소 시험에서는 Unicode 노드 2개·관계 1개·3 point의 속성·payload·float32 벡터가
복원 전후 같은지를 비교합니다. 파일의 UID/GID·mode·SHA도 엔진 재기동 전에 비교하고,
실행 중 원본의 백업 거절, 이미 있는 대상 볼륨 거절, 손상 archive 거절을 확인합니다.
자신의 전체 구축본에서도 이 대조와 원래 검사를 마친 범위만 복구 완료로 기록하세요.

## 7. 보관과 정리

보관 중인 원래 볼륨은 복원 검사가 끝날 때까지 유지하세요. 완료한 뒤에는 자신이 만든 점검용
컨테이너·네트워크·볼륨만 정확한 이름으로 제거합니다. `docker system prune`이나 전체 볼륨
삭제 명령은 사용하지 않습니다.

별도 보관 위치에는 해시를 확인한 백업과 필요한 복원 기록을 남깁니다. `content-metrics.json`과
`.sha256`은 이후 복원의 대조 기준이므로 백업과 함께 보관하세요. 임시 인증 파일·검사 파일은
삭제합니다. 운영 연결로 전환하기 전에 [사용자 매뉴얼](internal_user_manual.md)의 건강 점검과
첫 질의, 자신의 원래 CQ 결과를 확인하세요.
