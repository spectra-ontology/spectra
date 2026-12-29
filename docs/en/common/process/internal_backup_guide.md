# Back up and restore a local database build

**English** · [한국어](../../../common/process/internal_backup_guide.md)

This guide covers disaster recovery for Neo4j and Qdrant built from original materials on your own PC or allocated server. **Stop writes, shut down both databases cleanly, then preserve a consistent point in time and restore to new, empty volumes.** A Docker volume retains database files when you recreate a container.

**Use this backup to recover your own build.** The Neo4j volume includes its authentication
data. Verifying citations also requires the original documents, parsed files, and settings from
the same point in time. Give colleagues the source distribution so they can
[build only the materials they need](internal_install_guide.md#bounded-examples) on their PC or allocated server.

| What you want to do | Where to read |
|---|---|
| Back up your current build | Follow [what to keep](#1-what-belongs-in-the-backup) through [archive and hash verification](#4-%EB%B3%BC%EB%A5%A8%EC%9D%84-%EC%95%95%EC%B6%95%ED%95%98%EA%B3%A0-%ED%95%B4%EC%8B%9C%EB%A5%BC-%EB%B4%89%EC%9D%B8%ED%95%9C%EB%8B%A4) in order |
| Test a restore from an existing backup | Follow [common setup and backup selection](#2-verify-docker-and-the-backup-targets), then [restore into new volumes](#5-%EC%83%88-%EB%B9%88-%EB%B3%BC%EB%A5%A8%EC%9C%BC%EB%A1%9C-%EB%B3%B5%EC%9B%90%ED%95%9C%EB%8B%A4), and finally [compare contents and queries](#6-%EC%97%94%EC%A7%84%EC%9D%84-%EA%B8%B0%EB%8F%99%ED%95%9C-%EB%92%A4-%EB%82%B4%EC%9A%A9%EA%B3%BC-%EC%8B%A4%EC%A0%9C-%EC%A7%88%EC%9D%98%EB%A5%BC-%EB%B9%84%EA%B5%90%ED%95%9C%EB%8B%A4) |
| Finish a test and return to service | [Retention and cleanup](#7-retention-and-cleanup) |

Open a Bash terminal for maintenance and run the steps in order **in the same shell** in your build directory. Section 2 configures the shell to exit on error. If a command fails, fix the cause, open a fresh terminal, and verify the targets and paths. Section 2 branches according to whether you are taking a new backup or restoring an existing one. The restore commands reuse values set earlier in the same shell.

```mermaid
flowchart TD
    A["Stop writes<br/>Record content metrics and stop DBs cleanly"] --> B["Keep databases, original files,<br/>code, configuration, and state from the same point in time"]
    B --> C["Read each archive in full and verify its hash"]
    C --> D["Restore to new, empty volumes"]
    D --> E["Before startup: compare files,<br/>permissions, and hashes"]
    E --> F["Start with the same database images"]
    F --> G["After startup: compare saved metrics<br/>and check the original queries and CQs"]
```

Copying the files to new volumes leaves you **at the start of restore verification**. Record recovery as complete only for the scope that passes the checks before and after startup and the original competency questions (CQs) and workflows. We tested the procedure on a small dataset under an independent Docker daemon. The data contained two nodes and one relationship with Unicode properties, plus three 1024-dimensional vectors from a freshly downloaded pinned BGE-M3 model. Verify your own complete build separately with the procedure below and its original CQ and workflow checks.

## 1. What belongs in the backup?

| What to keep | Why |
|---|---|
| Every Neo4j `/data` named volume and the Qdrant `/qdrant/storage` named volume | Graph, authentication store, vectors, payload, and index configuration |
| Original materials, parsed outputs, `ontology/input`, `ontology/output`, and derived settings from the same point in time | Connect paths cited by the databases with the evidence used in the build |
| Local scope, bootstrap state, run records by stage, model revisions, any extra embedding profile JSON files, and original CQ results | Record which scope and code produced the build |
| Source commit, personal code or schema changes, release file manifest, image digests, service users, and volume mappings | Recover the same code, storage formats, permissions, and paths |
| Local `.env` and a separate secure procedure for authenticating the approved agent | Recover the Neo4j password and company CLI authentication |

The commands below archive only **named Docker database volumes**. Separately protect and back up the original materials and project files at the same shutdown point. If you use another model, keep the JSON profile referenced by `SPECTRA_EMBEDDING_CONFIG` in `.env`. A profile under `logs/` is also runtime configuration, so preserve it when clearing temporary logs. Store `.env` and company authentication files in a location with restricted access. Keep them out of public Git, distribution archives, and audit logs.

You can download a model again using its pinned revision and file hashes. The database restores Neo4j's authentication store with its data, so keep the original password. Passing a new `NEO4J_AUTH` value does not change that password. Keep the distribution manifest along with the source code that includes your own extensions so that recovery can use the same code. To record personal changes and integrate later versions of distributed source code, follow the [source update guide](internal_update_guide.md#7-keep-local-changes-when-updating-the-release-source).

<a id="2-내-docker와-대상부터-확인한다"></a>

## 2. Verify Docker and the backup targets

In Ubuntu Bash in WSL2, change to your build directory. Select the Docker daemon used for setup, which is the service that runs containers, and verify the names, ports, and volumes in the output. The new backup example uses **one RAN1 instance and a shared Qdrant instance**. Substitute your container names. To back up more WGs, repeat the Neo4j steps for each WG's `/data` volume. To restore an existing backup, prepare the shared environment, then follow the path for choosing a saved backup.

Keep the absolute path to the Python executable from the installation guide in `PY`. When opening a fresh terminal, set it to the distribution checkout's installed virtual environment. The smoke work tree has no virtual environment of its own, so when working there, use Python from the initial distribution checkout.

### Prepare the common environment and validation function

Use these shared steps for both new backups and existing restorations. They also work on a PC that does not have the original containers. First prepare the distributed source checkout and virtual environment, plus the settings and password in use when the backup was made. This example uses the CPU installation. For GPU, use `.venv`.

```bash
set -euo pipefail
PY="${PY:-$PWD/scripts/common/bootstrap/.venv-cpu/bin/python}"
if [[ "$PY" != /* || ! -x "$PY" ]]; then
  printf 'Stopped. Set PY to the absolute path of the distribution virtual environment Python.\n' >&2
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

`TAR_IMAGE` is the file-copy image used to run `tar`, `sync`, and disk inspection without network access. The setup downloads the pinned image if Docker does not have it. For Docker downloads on the company network, use the [installation guide's proxy and certificate settings](internal_install_guide.md#41-network-destinations-and-proxy). Choose the actual database recovery images separately in section 6 by comparing them with the backup record. `BACKUP_DIR` must exist at the same path on the machine running the Docker daemon. With a remote daemon, the bind-mount source also belongs on that host. Distinguish local WSL2 paths from paths such as `/work` and `/workspace` in an isolated Docker environment.

Define the following function **once, in the same shell**. The three modes use the same measurement code. `record` saves metrics from the original before the backup. `compare` checks both original and restored databases against those metrics. `restored` checks only the restored databases, without accessing the originals. The function reads graph and vector data in sequence, so the time depends on dataset size.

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
                        raise SystemExit('Named or multi-vector collection requires a separate check: ' + name)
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
    raise SystemExit('Usage: backup_validation record|compare|restored')
root = pathlib.Path(os.environ['BACKUP_DIR'])
if not root.is_dir():
    raise SystemExit('Check the existing backup directory')
metrics = root / 'content-metrics.json'
checksum = root / 'content-metrics.json.sha256'
if mode == 'record':
    if metrics.exists() or checksum.exists() or metrics.is_symlink() or checksum.is_symlink():
        raise SystemExit('Saved backup metrics already exist. Use a new backup directory.')
else:
    raw = metrics.read_bytes()
    parts = checksum.read_text().split()
    if (len(parts) != 2 or parts[1] != metrics.name
            or hashlib.sha256(raw).hexdigest() != parts[0]):
        raise SystemExit('Backup metrics SHA256 mismatch')
    saved = json.loads(raw)
    if saved.get('format') != 1 or not isinstance(saved.get('measured'), dict):
        raise SystemExit('Check the backup metrics format')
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
        raise SystemExit('Check that the database is running before measuring: ' + name)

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
        print('Saved pre-backup content metrics:', metrics)
        raise SystemExit(0)
    if original != expected:
        raise SystemExit('Original differs from the pre-backup metrics. Use restored mode to verify only the recovered database.')

restored = measure(os.environ['RESTORED_NEO_URI'], os.environ['RESTORED_QDRANT_URL'])
if restored != expected:
    raise SystemExit('Restored content or collection settings differ from the pre-backup metrics')
print(json.dumps(dict(result='equal', mode=mode, measured=restored), ensure_ascii=False, indent=2))
PY
}
```

### For a new backup, set the source containers and a new backup directory

The following example uses one RAN1 instance and a shared Qdrant instance. Verify the actual container names.

```bash
export NEO_CONTAINER=neo4j-tdoc
export QDRANT_CONTAINER=qdrant
NEO_VOLUME="$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$NEO_CONTAINER")"
QDRANT_VOLUME="$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/qdrant/storage"}}{{.Name}}{{end}}{{end}}' "$QDRANT_CONTAINER")"
export NEO_VOLUME QDRANT_VOLUME
if [[ -z "$NEO_VOLUME" || -z "$QDRANT_VOLUME" ]]; then
  printf 'Stopped. Confirm that both databases have a named volume attached.\n' >&2
  exit 1
fi
printf 'Neo4j volume: %s\nQdrant volume: %s\n' "$NEO_VOLUME" "$QDRANT_VOLUME"
mkdir -p "$HOME/spectra-personal-backups"
BACKUP_DIR="$(mktemp -d "$HOME/spectra-personal-backups/db.XXXXXXXX")"
export BACKUP_DIR
printf 'Backup directory: %s\n' "$BACKUP_DIR"
```

**Verify the targets.** Confirm that both volume names are printed. If a value is empty, verify whether the mount is a named volume before continuing. Apply the procedure only to your own services.

### To restore an existing backup, select its directory

This path neither creates a new backup directory nor reads the original containers. Replace the example with your saved backup path and **go directly to section 5**. Sections 3 and 4 are for taking a new backup.

```bash
export BACKUP_DIR=/path/to/your/backup
if [[ ! -d "$BACKUP_DIR" ]]; then
  printf 'Stopped. Specify the directory holding the backup.\n' >&2
  exit 1
fi
```

### Check available space for the backup

The command reports the source volume file sizes and the available space at the backup path. The first two lines are volume sizes in KiB, and the final table identifies the backup filesystem.

```bash
for volume in "$NEO_VOLUME" "$QDRANT_VOLUME"; do
  docker run --rm --network none --user 0:0 \
    --mount "type=volume,src=$volume,dst=/data,volume-nocopy,readonly" \
    --entrypoint du "$TAR_IMAGE" -sk --apparent-size /data
done
df -Pk "$BACKUP_DIR"
```

**Reserve comfortably more free space than the sum of the two volumes before continuing.** Allow room for archive headers and filesystem overhead, and add the size of separate source and configuration backups if they are on the same disk. Choose another backup location if needed. An archive interrupted by a lack of disk space is incomplete.

### Stop writes and record the original content metrics

Stop collection, loading, question runs, and scheduled jobs. Include other WG jobs that use the shared Qdrant instance. Keep the databases available for reads and use the following command to capture their current content metrics. For another WG, set `SOURCE_NEO_URI` to that WG's port.

```bash
export SOURCE_NEO_URI=bolt://127.0.0.1:7687
export SOURCE_QDRANT_URL=http://127.0.0.1:6333
backup_validation record
```

After confirming that the command saved the pre-backup content metrics, **keep writes paused as you complete sections 3 and 4**. `content-metrics.json` and its `.sha256` record node and relationship metrics and each collection's payload, vector, and configuration metrics. They are reference values for the backup point, rather than copies of source files or individual vectors. Store them with the database archives and `storage-identity.json`.

<a id="3-정상-중단과-신원을-기록한다"></a>

## 3. Shut down cleanly and record the storage identity

When loading and updates are finished, inspect the database logs for ongoing work and errors that might affect shutdown. A large Neo4j graph or active transactions can take longer than 60 seconds to stop. You can raise `STOP_TIMEOUT_SECONDS` below based on a previously measured clean shutdown time and some headroom. If the timeout forces termination, start the database again, shut it down cleanly, and check the state before taking a backup.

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
        raise SystemExit('Could not verify a clean shutdown: ' + name)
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
        raise SystemExit('Check the exit code and database logs, then shut down cleanly and retry: ' + name)
    mount = [m for m in obj['Mounts'] if m['Destination'] == target]
    if len(mount) != 1 or mount[0]['Type'] != 'volume':
        raise SystemExit('One named volume is required: ' + name)
    volume = mount[0]['Name']
    active = docker('ps', '--filter', 'volume=' + volume, '--format', '{{.Names}}').strip()
    if active:
        raise SystemExit('Another running container is using the volume: ' + active)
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
print('Recorded stopped state, images, users, and volumes')
PY
```

**Verify the result.** Confirm that the command reports the recorded container state, images, users, and volumes and that `storage-identity.json` exists. The record contains image, user, and storage paths. It omits the full `docker inspect` output and `Config.Env` because they can contain credentials.

Neo4j must exit with code `0`. A Qdrant exit code of `143` is treated as a clean SIGTERM only if its last 40 log lines since the current run's `StartedAt` contain `SIGTERM received; starting graceful shutdown`, and the stopped-state and OOM checks pass. The record retains the actual exit code. If you see any other exit code, check the database logs, resolve the cause, and shut down cleanly before continuing. Copying storage files after a clean database shutdown is called a **cold backup**. If a shutdown is forced, record it and confirm a clean stop before proceeding.

<a id="4-볼륨을-압축하고-해시를-봉인한다"></a>

## 4. Archive the volumes and verify their hashes

Define the following function in the same shell. The temporary container creates the archive as root and preserves original numeric file ownership (UID/GID) and permission bits (mode). Record the archive creator separately from the user under which the database runs. Preserve file ownership during restoration.

`volume-nocopy` prevents the image's default `/data` content from being copied automatically to an empty volume. Keep it on all temporary mounts so the Qdrant volume never acquires Neo4j directories. Preserve permissions instead of applying an arbitrary `chown -R` to restored files.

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
print('Read and checked both archives in full, including SHA256 and fsync')
PY
(cd "$BACKUP_DIR" && sha256sum --strict -c neo4j.tar.gz.sha256 qdrant.tar.gz.sha256)
```

**Verify the result.** After two hash checks return `OK`, copy the archives and their `.sha256` sidecars, `storage-identity.json`, and the pre-backup `content-metrics.json` and its `.sha256` to the separate retention location. Confirm that the originals, configuration, state, and source from [section 1](#1-what-belongs-in-the-backup) represent the same point in time. At this point, archive creation and file-integrity checks are complete, **but a restore has not been tested**. After restoring to new volumes, mark only the scope that passed both the content and actual query checks in [section 6](#6-%EC%97%94%EC%A7%84%EC%9D%84-%EA%B8%B0%EB%8F%99%ED%95%9C-%EB%92%A4-%EB%82%B4%EC%9A%A9%EA%B3%BC-%EC%8B%A4%EC%A0%9C-%EC%A7%88%EC%9D%98%EB%A5%BC-%EB%B9%84%EA%B5%90%ED%95%9C%EB%8B%A4) as verified.

SHA256 detects damaged files. To detect replacement of both an archive and its hash file, compare the hash with a copy kept in a separate, access-controlled location. Apply company retention, encryption, and access policy because the backup contains personal data and authentication storage.

To resume work on the original instances, use `docker start "$NEO_CONTAINER" "$QDRANT_CONTAINER"`. Run the restoration test on new volumes. Before comparing original and restored databases in [section 6](#6-%EC%97%94%EC%A7%84%EC%9D%84-%EA%B8%B0%EB%8F%99%ED%95%9C-%EB%92%A4-%EB%82%B4%EC%9A%A9%EA%B3%BC-%EC%8B%A4%EC%A0%9C-%EC%A7%88%EC%9D%98%EB%A5%BC-%EB%B9%84%EA%B5%90%ED%95%9C%EB%8B%A4), pause writes on both again. If the original has changed or is unavailable, use `backup_validation restored` to compare the restored databases with the pre-backup metrics alone.

<a id="5-새-빈-볼륨으로-복원한다"></a>

## 5. Restore to new, empty volumes

First verify the archive hashes, internal paths, and entry types. Create new empty volumes only after these checks pass. The example stops if a target volume name already exists. Preserve the existing volume and choose a different name.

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
        raise SystemExit('Archive SHA256 mismatch: ' + label)
    with tarfile.open(path, 'r:gz') as archive:
        for member in archive:
            name = pathlib.PurePosixPath(member.name)
            link = pathlib.PurePosixPath(member.linkname)
            if name.is_absolute() or '..' in name.parts or member.isdev() or member.isfifo():
                raise SystemExit('Archive contains an unsupported path or entry type')
            if (member.issym() or member.islnk()) and (link.is_absolute() or '..' in link.parts):
                raise SystemExit('Link points outside the archive')
            if member.isfile():
                with archive.extractfile(member) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        pass
existing = set(subprocess.check_output(['docker', 'volume', 'ls', '--format', '{{.Name}}'],
                                       text=True).splitlines())
for env_name in ('RESTORE_NEO_VOLUME', 'RESTORE_QDRANT_VOLUME'):
    name = os.environ[env_name]
    if not name or name in existing:
        raise SystemExit('Restore destination volume already exists: ' + name)
if os.environ['RESTORE_NEO_VOLUME'] == os.environ['RESTORE_QDRANT_VOLUME']:
    raise SystemExit('Neo4j and Qdrant require distinct, unused volume names')
print('Archives verified and both destination names are unused')
PY
```

After the command reports that the archives passed validation and both names are new, run the restore below. Use your own maintenance window and make sure another job is not using the same names.

### Check recovery space before creating volumes

The first output is the total size of regular files from both archives in KiB. The following table shows free space in the Docker container's root filesystem. It is a preliminary check. The restore function also checks the actual target volume just before extraction. Budget for **uncompressed size**, not the size of the archive. This procedure creates volumes with the default `local` driver. If you use a different volume driver or device, verify free space on that storage separately.

```bash
python3 -B - <<'PY'
import os, pathlib, tarfile
root = pathlib.Path(os.environ['BACKUP_DIR'])
total = 0
for label in ('neo4j', 'qdrant'):
    with tarfile.open(root / (label + '.tar.gz'), 'r:gz') as archive:
        total += sum(member.size for member in archive if member.isfile())
print('Total size of regular files to restore (KiB):', (total + 1023) // 1024)
PY
docker run --rm --network none --entrypoint df "$TAR_IMAGE" -Pk /
```

**Reserve the sum of the file sizes, space for directories and filesystem overhead, and room for growth after the databases start.** If the original database and backup archives are on the same device, account for their usage. Under Docker Desktop, check both the Windows virtual disk limit and the space on the host. WSL's `df` alone cannot tell you how much storage is available to Docker.

```bash
restore_volume() {
  local volume="$1" label="$2"
  (cd "$BACKUP_DIR" && sha256sum --strict -c "$label.tar.gz.sha256") || return 1
  local existing
  existing="$(docker volume ls --format '{{.Name}}')" || return 1
  if [[ -z "$volume" ]] || [[ $'\n'"$existing"$'\n' == *$'\n'"$volume"$'\n'* ]]; then
    printf 'Stopped. Volume already exists or the name is empty.\n' >&2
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
    raise SystemExit('Check the free space output for the restore target')
available = int(rows[1].split()[3]) * 1024
path = pathlib.Path(os.environ['BACKUP_DIR']) / (os.environ['RESTORE_LABEL'] + '.tar.gz')
with tarfile.open(path, 'r:gz') as archive:
    required = sum(member.size for member in archive if member.isfile())
if available <= required:
    raise SystemExit('Stopped. The target volume free space is at or below the total file size.')
print('Restore target space check in bytes:', 'available=', available, 'files=', required)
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

If restoration fails, identify the cause and restart with **different new volume names**. Keep failing volumes marked incomplete and unattached to the database.

### Compare files before starting the databases

The check reads the backup archive and restored volume and compares sorted records of paths, entry types, numeric UID/GID, mode, and file size and SHA256. Run it **before startup**, when transaction logs and lock files have not yet changed. The restored volume is mounted read-only.

**Verify the result.** Confirm that the file comparison reports `OK` for both Neo4j and Qdrant before starting the databases.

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
            raise SystemExit('Unhandled archive entry type: ' + member.name)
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
        raise SystemExit(label + ' restored files, owners, modes, or hashes differ')
    digest = hashlib.sha256(json.dumps(actual, sort_keys=True).encode()).hexdigest()
    print(label + ' file comparison OK: ' + digest)
PY
```

If the archive contains unhandled types such as hard links or device files, stop because the general file procedure does not cover them. Retain the original archive and report that validation stopped instead of skipping the entry and marking recovery successful.

<a id="6-엔진을-기동한-뒤-내용과-실제-질의를-비교한다"></a>

## 6. Compare content and actual queries after startup

### Start with the images and users recorded at backup time

Use **the same image digests from the backup**, the recorded service users, and the restored volumes for the test instances. A digest identifies specific image contents. Connect to Neo4j with the original password.

The command below uses `image_id` and `repo_digests` from `storage-identity.json` to find local images, and checks that the actual image IDs match the backup. If an image is missing, obtain it by the recorded digest under company CA policy. `TAR_IMAGE` is for copying files. Start the restored databases with their separate `RESTORE_NEO_IMAGE` and `RESTORE_QDRANT_IMAGE` settings. Update database versions separately after recovery is verified.

If the original services are still running, assign distinct names and different ports on `127.0.0.1`. Publish to loopback on a normal bridge network, and verify `NetworkSettings.Ports` and actual connectivity. Docker `--internal` networks can disable port publishing.

This example runs a **restore test** alongside the original RAN1 instance. Run it in a personal environment where these ports are free. Use the image and user values from the storage identity record. Pick another name when the sample name is already in use. The sample allocates a small amount of memory for a storage read test, not a sizing recommendation for a full build.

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
    raise SystemExit('Exactly one image record is required for the backup target')
row = matching[0]
expected = row['image_id']
if not isinstance(expected, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', expected):
    raise SystemExit('Unexpected backup image ID format')
candidates = [expected] + [value for value in row.get('repo_digests', [])
                           if isinstance(value, str) and re.fullmatch(r'.+@sha256:[0-9a-f]{64}', value)]
for candidate in dict.fromkeys(candidates):
    result = subprocess.run(['docker', 'image', 'inspect', candidate],
                            capture_output=True, text=True)
    if result.returncode:
        continue
    actual = json.loads(result.stdout)
    if len(actual) != 1 or actual[0].get('Id') != expected:
        raise SystemExit('Local image ID differs from the image used at backup time')
    print(expected)
    break
else:
    raise SystemExit('The original image is required. Obtain it using the recorded repo_digests.')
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
    raise SystemExit('The password cannot be represented in an env-file')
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
    printf 'Stopped. Restored Qdrant was not ready within %s seconds.\n' \
      "$RESTORE_QDRANT_READY_SECONDS" >&2
    docker inspect --format 'status={{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}}' \
      "$RESTORE_QDRANT_CONTAINER" >&2 || true
    printf 'Check the container logs locally using docker logs --tail 40 %s\n' \
      "$RESTORE_QDRANT_CONTAINER" >&2
    exit 1
  fi
  sleep 1
done
curl --noproxy localhost,127.0.0.1 --fail --silent --show-error \
  --connect-timeout 2 --max-time 10 http://127.0.0.1:16334/collections
```

Like the smoke runner, the script waits up to 60 seconds for Qdrant's `/readyz`. Individual calls are capped at two seconds, so the last call and sleep interval can extend the elapsed time slightly. For a large backup, increase `RESTORE_QDRANT_READY_SECONDS` based on a previously measured startup time. If the check times out, the script prints only the container state, exit code, and OOM flag and exits the shell. Inspect logs locally, and remove credentials and personal material before sharing excerpts.

Neo4j also takes time to start. If startup fails, check that test container's logs and resolve the cause. The command passes the password in a temporary `0600` env-file and removes it after starting Neo4j. The value is also in the Docker container settings, so keep the full `docker inspect` output private.

### Compare the restored data with the pre-backup metrics

Immediately before measuring, verify that writes to the restored databases are stopped. The shared function checks the running state of the containers, but the operator must confirm that writers are paused. Wait for the databases to accept queries, then set the following connection URLs in the same shell.

```bash
export RESTORED_NEO_URI=bolt://127.0.0.1:17688
export RESTORED_QDRANT_URL=http://127.0.0.1:16334
```

**If you retained the original database and it has not changed since backup**, compare both the original and restored databases with the pre-backup metrics. Run the comparison in the same Bash session as the restore. If you opened a new shell, repeat the shared setup from section 2, including the `backup_validation` function and `BACKUP_DIR`, then set the names and URLs of the existing restore containers. Set the original container names and URLs separately.

```bash
export NEO_CONTAINER=neo4j-tdoc
export QDRANT_CONTAINER=qdrant
export SOURCE_NEO_URI=bolt://127.0.0.1:7687
export SOURCE_QDRANT_URL=http://127.0.0.1:6333
```

Check that you have sufficient memory to run the original and restored databases together. If the originals are stopped, run `docker start "$NEO_CONTAINER" "$QDRANT_CONTAINER"` after verifying the names. Stop all loads, updates, question executions, and scheduled work on both sides, then run the comparison.

```bash
backup_validation compare
```

**If you lost the original PC or volumes, or the original build has changed since backup**, run the command below to compare only the restored data. This mode does not access any original containers, URLs, or files. Define the shared function from section 2 and set `BACKUP_DIR`, the restore container names, and connection URLs before executing it.

```bash
backup_validation restored
```

In either path, `result: equal` and the corresponding `mode` show that the measured content matches the pre-backup metrics. The command rejects different collection names or settings, missing nodes, relationships or points, and different payload or vectors. It reads every entity and point sequentially, so allow time proportional to the dataset size.

> An older backup without `content-metrics.json` and its `.sha256` provides no reference metrics. If you still have the original, pause writes and take a new backup. Otherwise, verify files and ownership using section 5, run your original queries and CQs, and record separately that you could not compare with pre-backup metrics. Measuring the restored copy against expected values generated from itself does not verify recovery.

### Put the checked restoration into service

When carrying out an actual recovery, review how to attach the restored volumes with the original [Neo4j provisioner](../../../../scripts/common/infra/provision_neo4j_instance.py) and [Qdrant configuration](../../../../scripts/common/infra/qdrant/docker-compose.yml). Preserve import mounts, APOC, permissions, ports, users, and passwords. The test containers above omit some operational settings, so finish this review before the switch.

Put a restored database into service after it passes the procedure above. A first build using `install.sh` starts with empty databases. To resume a bootstrap run, you need the original inputs, derived outputs, scope, and state from the same point in time. The run fingerprint and CQ checks must also pass.

Include the following in the recovery record.

- SHA256 of the pre-backup metrics, comparison mode (`compare` or `restored`), node and relationship counts, and sorted hashes of labels, types, and properties.
- Qdrant collection names, settings and point counts, and hashes of all point IDs, payload, and full vectors.
- Vector comparisons over float32 bytes in a fixed order rather than rounded JSON.
- The result of the same original read queries, plus necessary real CQs and health checks.
- Actual image IDs and digests, model revision, scope, user and volume mappings, and restore records.

In the small test, two Unicode nodes, one relationship, and three points kept the same properties, payload, and float32 vectors before and after restoration. The test compared file UID/GID, mode, and SHA before restarting the engines, and checked that the procedure rejected an archive from a running source, an existing target volume, and a damaged archive. In a full build, record only the scope that passed these comparisons and the original checks as recovered.

## 7. Retention and cleanup

Keep the original volumes until restore verification is complete. Afterwards, remove only the test containers, networks, and volumes that you created, using their exact names. Avoid `docker system prune` and commands that remove every volume.

Keep the verified backup and relevant recovery records in the separate retention location. Store `content-metrics.json` and its `.sha256` alongside the backup for future comparisons. Remove temporary credential and test files. Before switching to the recovered service, run the health checks and first query from the [user manual](internal_user_manual.md) and check your original CQs.
