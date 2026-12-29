# Internal installation guide

**English** · [한국어](../../../common/process/internal_install_guide.md)

This guide explains **how to download official 3GPP and ETSI source documents in your own environment and build
the ontology, knowledge graph, and vector DB**. Use the resulting materials with approved agents for questions, feature planning, and reports.
See the [project overview](internal_project_overview.md#project-acknowledgments) for ownership, maintenance, and Samsung Electronics’ support.

First choose the environment and whether it is shared using the [personal PC/server decision](internal_agent_workflow.md#installation-target).
For Windows/WSL2, start at Section 2.1; for direct Linux Ubuntu installation, start with the Ubuntu tools and Engine
preparation in Section 2.2. On a shared server, the administrator first allocates OS, Python, Docker, source, data, DB, ports, storage, and permissions
in an isolated environment. Restart existing services only after the administrator checks the impact.
Choose [where to run the installer and what resources to use](#installation-target) separately from the materials to collect.

Start by **checking the build, search, and update flow with representative materials**.
If the smoke test has passed, send [one question](internal_user_manual.md#first-question) to your
current Claude Code or Codex session. The agent checks existing sources first. If more are needed,
build the selected materials in a separate, empty database environment.

| Current task | Sections to follow |
|---|---|
| Prepare Windows, WSL2, Docker, and the download environment | Sections 1–4 |
| Check installation, KG, and vector search connections with small inputs | Section 5.1 |
| Select a specification and Release or meeting materials for your question | Section 5.2 |
| Review source documents and prepare personal inputs | Section 5.3, before the corresponding generation/loading stage |
| Initial build including E5 (email query context and review) | Installation preparation in Section 6 → collection and review inputs in Section 5.3 → actual build in Section 7 |
| Prepare installation → build → check completion for a work scope | Section 6 → Section 7 → Section 9 |
| Diagnose failures and resume | Sections 8 and 10 |

This is the **authoritative guide** for installation and initial-build commands. Read the
[getting-started guide](internal_agent_workflow.md) when choosing your goal and scope with an agent, and compare the
[completion criteria](internal_deployment_readiness.md#%EC%B5%9C%EC%8B%A0-%EC%9E%91%EC%97%85-%EC%86%8C%EC%8A%A4%EC%9D%98-%EC%B5%9C%EC%A2%85-%EC%9D%B8%EC%88%98-%EC%A1%B0%EA%B1%B4) for the chosen execution path.
After building, continue with the [user manual](internal_user_manual.md). For runner changes or
investigation of resume conditions, consult the [bootstrap README](../../reference/scripts/common/bootstrap/README.md).

The default local embedding model for initial builds and small validation is `BAAI/bge-m3`. After building, follow the
[embedding guide](internal_embedding_guide.md) to compare or switch to another local model.

## 1. Understand this before installing

You receive code, schemas, manual configuration, collection lists, and skills. Each PC downloads source documents directly,
parses their bodies, and generates the graph and search vectors. The first run needs time
to download materials, packages, and models, and to parse and embed them.

| Term in this guide | Meaning |
|---|---|
| Ontology and KG | The ontology defines item types, properties, and relationships; the KG (knowledge graph) is the actual items and relationships stored in Neo4j |
| Model weights | Files containing a pretrained model's numerical parameters. The default embedding model is `BAAI/bge-m3`, downloaded and used on each PC |
| Embedding and VDB | Embedding converts bodies and queries into search vectors; the VDB (vector DB) stores those vectors and bodies in Qdrant |
| WG and materials | WG means working group; materials include meeting materials, TS (Technical Specifications), CR (Change Requests), TR (Technical Reports), and email |
| CQ and gate | A CQ is a competency question the built knowledge must answer; a gate is a check before proceeding to the next stage |
| CLI and approved agent | A CLI is a program run in a terminal. An approved agent is a company-authorized tool such as Claude Code or Codex; an approved CLI is the connection path for invoking it by command |
| Email E0–E5 | Email processing stages: E0 collection/normalization, E1 email KG, E2 email VDB, E3 document linking, E4 link status/metrics, E5 query context/review |

After preparing model files, parse source documents downloaded on your PC and create search vectors and databases anew.
The default build generates vectors using a pretrained model as supplied. Distinguish this
from training a new model on your own documents.

Even with the same code, results depend on the selected WGs, meetings, and source editions. Preserve selections, download
records, model revisions (pinned versions), and CQ results together to identify your build scope.
A file's SHA-256 is a hash used to compare whether its content is identical.

Follow the [deployment readiness guide](internal_deployment_readiness.md#%EC%83%88-%EA%B0%80%EC%83%81%ED%99%98%EA%B2%BD%EC%9D%98-%EC%84%A4%EC%B9%98%ED%86%B5%ED%95%A9-%EA%B2%80%EC%A6%9D)
for the installation-environment and small-build check sequence.
Confirm package/model versions and actual search results through your own execution records.
Section 2.3 gives measured package and model sizes. Measure processing time, memory use, and disk
usage for the materials you select.

### Prepare a new DB environment

Several loaders and validators use `localhost` and fixed ports, container names, and volume names.
Run installation on **a new empty PC**, or in **an isolated environment** where both `localhost` and the Docker daemon (container management server)
connect to new databases. Check **the daemon and network actually connected**, rather than the choice of Desktop or Engine product.
Run these queries after completing Docker connection and permissions in Section 2.2.

```bash
docker info --format 'daemon={{.ID}} root={{.DockerRootDir}}'
docker ps -a
docker volume ls
```

The same daemon ID means the same container/volume environment. Even with different IDs, host `localhost` ports
may be shared. In addition to distinguishing the daemon from existing ones, check that the DB ports and fixed-name
containers and volumes are unused. Small validation uses ports 7474/7687 for RAN1 Neo4j and
6333/6334 for Qdrant; the runner performs the actual empty-environment check. Separating code folders or WSL distributions
alone does not satisfy these conditions. In particular, Desktop WSL Integration can let multiple
distributions use the same daemon. Changing the context, `DOCKER_HOST`, or connected daemon during a run
changes it from the saved daemon ID, so the same validation run cannot simply continue.

First execution rejects environments with existing data. Prepare a new PC or an environment with
a separate Docker daemon and network rather than deleting existing containers or volumes to pass the check.
Apply these conditions to another scoped build or restoration on the same PC as well.

## 2. Prepare Windows and Ubuntu

### 2.1 Prepare WSL2 in PowerShell

In administrator PowerShell, check available distributions and install Ubuntu 22.04.
If it is already installed, inspect the list first. Windows updates, a restart, and Linux account creation
may be required. The [Microsoft WSL installation guide](https://learn.microsoft.com/en-us/windows/wsl/install) is authoritative for current requirements and commands.

```powershell
wsl --list --online
wsl --install -d Ubuntu-22.04
wsl --list --verbose
wsl --version
```

In the `wsl --list --verbose` output, confirm that your Ubuntu has `VERSION` `2`. Subsequent commands are
**Bash commands in the Ubuntu terminal**, except blocks explicitly marked PowerShell.

<a id="22-docker-desktop을-연결한다"></a>

### 2.2 Connect Docker

On a Linux Ubuntu server, use the common-tools and Engine instructions below and skip Desktop/WSL-specific setup.
For an existing shared Engine, ask the administrator to prepare connection and permissions rather than
applying the restart commands below directly. Follow the [getting-started guide](internal_agent_workflow.md#installation-target) for environment entry points and roles.

This section prepares common tools and checks the Docker connection. **On Windows/WSL2, choose either Desktop or
WSL2 Engine**. On a Linux Ubuntu server, check access in the current session to the Engine prepared by the administrator.
**CA means Certificate Authority**. In environments where the company intermediates HTTPS connections,
register the CA certificate supplied by the responsible team in the trust store. If a corporate proxy or CA
is required, first prepare the shell proxy in Section 4.1 and Ubuntu CA in Section 4.2.
Configure and start the Engine daemon after installing the packages below.

#### Execution permissions and common tools

**User and agent roles:** The user runs OS package installation, corporate CA installation, group changes, and daemon
startup requiring `sudo` directly in their own terminal. Claude Code and Codex provide the necessary commands and
checks and inspect the results. The agent performs ordinary-user inspection, configuration, and validation.
Enter passwords only in the user terminal.
Run subsequent installation and build scripts under the same ordinary user account. Neo4j reads parsed outputs using
that user's UID/GID; keep ordinary-user execution rather than running the whole installer with `sudo`.

First prepare common OS tools. If `apt-get` already fails on a network requiring corporate certificates,
prepare the system CA and proxy first using [Section 4](#4-prepare-network-access-ca-trust-and-the-approved-cli-option) and your internal team's procedure.
Check the OS and architecture with `cat /etc/os-release` and `uname -m`. The package commands below
target Ubuntu 22.04. On an existing Ubuntu 20.04 installation, availability of Python 3.10 or
Compose V2 packages may differ; check your company's approved installation procedure.
Select a separately prepared Python 3.10 through `PYTHON`, and preserve
`/usr/bin/python3` used by the OS and LibreOffice.

```bash
sudo apt-get update &&
sudo apt-get install -y git curl python3.10-venv python3.10-dev build-essential pkg-config \
  libxml2-dev libxslt1-dev aria2 p7zip-full libreoffice-writer python3-uno pandoc libarchive13 ca-certificates &&
python3.10 --version &&
/usr/bin/python3 -c 'import uno; from com.sun.star.beans import PropertyValue; print("LibreOffice UNO ready")'
```

Expected output is `Python 3.10.x` and `LibreOffice UNO ready`. Recovery of Word conversions uses the system
`/usr/bin/python3` and LibreOffice's `python3-uno`, rather than installing `uno` or `com` through pip.

#### Inspect the existing installation and choose a path

On Windows/WSL2, choose **one of the following two paths** permitted by your company. On Linux Ubuntu,
apply Engine preparation in path B and the common completion check, skipping Windows installation-folder inspection.
Use the following to inspect the current environment. The Windows installation folder is reference information;
identify the actual connection target through context and daemon queries. If `DOCKER_CONTEXT` is set, that
context takes precedence; otherwise, if `DOCKER_HOST` is set, that address takes precedence over the default context.
Compare environment-variable values with the connection addresses below locally, and preserve the context/environment variables until the target is confirmed
([Docker context guide](https://docs.docker.com/engine/manage-resources/contexts/)).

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

If Docker already works, preserve its installation, data, and settings. On Windows/WSL2, choose
**either Desktop integration or the Engine inside WSL as this installation's Docker connection**. Avoid starting both in the same Ubuntu;
check existing data and settings before choosing the daemon.

<a id="docker-desktop"></a>

#### Path A: Docker Desktop WSL Integration

Install and start company-approved Docker Desktop and choose the WSL2 backend.
Enable your Ubuntu under `Settings > Resources > WSL Integration`.
For this path, skip path B's separate Ubuntu Engine installation and continue to the **common completion check** below.
Compare component versions from `wsl --version` with [Docker's WSL2 requirements](https://docs.docker.com/desktop/features/wsl/).
WSL 2.1.5 or later is required; if an update is needed, run `wsl --update`
in PowerShell. The distribution list's `VERSION 2` and the WSL component version are separate items.

<a id="docker-engine-wsl"></a>

#### Path B: Install Docker Engine in WSL2 Ubuntu

For WSL2 without Desktop or direct Linux Ubuntu installation, prepare Engine and Compose V2.
On a shared server, check the administrator-prepared connection and use the new-install commands below only after confirming the need with the administrator.
The following targets Ubuntu 22.04. The [Compose V2 package](https://packages.ubuntu.com/jammy-updates/docker-compose-v2)
is in `universe` under `jammy-updates`. If using an internal Ubuntu mirror, check availability of this repository and package.
If an existing installation uses `docker-ce` packages from Docker's official repository, preserve
that installation. If Compose is missing, prepare `docker-compose-plugin` from the same official repository
([Compose installation guide](https://docs.docker.com/compose/install/linux/)); keep it separate from the Ubuntu package set below.
Before switching package families, review existing data and settings following [Docker's conflicting-package
instructions](https://docs.docker.com/engine/install/ubuntu/#uninstall-old-versions).

```bash
sudo apt-get update &&
apt-cache policy docker.io docker-compose-v2
```

Run the following when both packages have installation candidates. If candidates are absent, ask the responsible team
about `jammy-updates` and `universe` availability in the internal mirror.

```bash
sudo apt-get install -y docker.io docker-compose-v2
```

After successful installation, prepare ordinary-user access.

```bash
sudo groupadd -f docker && sudo usermod -aG docker "$(id -un)"
```

This path does not require access to `get.docker.com` or `download.docker.com`.
The `docker` group grants permission to manage the daemon, so register it according to your company's
policy ([Docker post-installation setup](https://docs.docker.com/engine/install/linux-postinstall/)).

<a id="docker-group-session"></a>

#### Apply the Docker supplementary group in a new session

**Apply the group change to the actual execution session.** `usermod` changes account settings, while running
terminals, Claude Code, and VS Code retain the old group list and do not acquire the new group automatically.
Check the following in a new Ubuntu terminal. If the group is applied, start the agent afresh from that terminal.

```bash
id -u
id -g
id -g "$(id -un)"
id -G
id -nG
```

The current `id -g` must equal the account's default group from `id -g "$(id -un)"`, and `id -nG` must include `docker`.
`id -G` is the current session's numeric group list. Check the same conditions in the session
where the agent will run the installer. If the new terminal still lacks the group, close the agent and Ubuntu sessions and log in again.
If the WSL distribution must still be terminated, first check the impact on running work. In PowerShell,
find its name with `wsl --list --verbose` and terminate only that distribution, for example with `wsl --terminate Ubuntu-22.04`.
See [WSL shutdown commands](https://learn.microsoft.com/en-us/windows/wsl/basic-commands#shutdown) and
[Docker group application](https://docs.docker.com/engine/install/linux-postinstall/).

The installer stops early when `docker` is the **current session's primary group** but differs from the account's default primary group.
An ordinary login using `docker` as a supplementary group is accepted.
`sg docker` and `newgrp docker` can change the primary GID and new files' group even when the UID stays the same.
The same UID may still allow access through owner permissions, but execution identity and file-group conditions
differ from an ordinary login; run installation, bootstrap, parsing, and loading with the account's default primary GID. This early check
blocks new installation runs under the documented condition; it does not instruct you to cancel all work already in progress.
Exit `sg/newgrp` shells and continue from an ordinary login. Preserve existing files and ownership rather than bulk-changing them to bypass the check.
If outputs already exist under another identity, inspect paths and owning UID/GID and agree on the recovery scope with the user.

Even if `sg` or `newgrp` is needed before a new login, use it **only for inspection**, such as `id` or `docker info`.
A successful query through `sg` does not change the group list of an already running agent.
Restart the installing agent in a new login session and confirm that session's groups and Docker access.

<a id="docker-daemon-start"></a>

#### Check whether the Engine daemon is running

On a network requiring a proxy or corporate CA, prepare [Section 4.1](#41-network-destinations-and-proxy) and [Section 4.2](#42-add-the-company-ca-to-the-trust-store) first.
For manual startup, use **`sudo dockerd` below when no proxy is needed**, or **`sudo env … dockerd` in Section 4.1 when a proxy is needed**.

**Start the Engine daemon.** After reopening Ubuntu, choose the path using `cat /proc/1/comm`.
If ordinary `docker info` already succeeds, retain the running daemon. If it fails, check groups and the
connection context first, and inspect `pgrep -a -x dockerd` for an existing process.
**If `pgrep` lists any process, skip the manual startup commands below.**
In that case, check the selected context, socket, and current session's permissions. If a configuration change requires
a restart, follow the graceful shutdown procedure in Section 4.1, wait until the target PID disappears, and restart from only one terminal.
Avoid starting a new daemon immediately after `pkill dockerd` or deleting its PID file.

- If the output is `systemd`, the user runs:

  ```bash
  if pgrep -a -x dockerd; then
    printf '%s\n' 'dockerd is already running. Skip startup and check the service manager and Docker context.'
  else
    sudo systemctl enable --now docker
  fi
  ```

- If the output is `init` or anything other than `systemd`, run the following in a separate Ubuntu terminal
  and leave that terminal open. Run installation and agent work in another Ubuntu terminal.

  ```bash
  if pgrep -a -x dockerd; then
    printf '%s\n' 'dockerd is already running. Skip startup and check the Docker context and access.'
  else
    sudo dockerd
  fi
  ```

  The daemon runs in that terminal's foreground, so password prompts and startup errors are visible immediately.
  Keep the startup command in the foreground rather than appending `&`. After WSL shuts down or restarts,
  repeat this manual startup. If `service docker start` ends with `unrecognized service`,
  use this path. If the company permits systemd, you can also follow [Microsoft's systemd setup](https://learn.microsoft.com/en-us/windows/wsl/systemd),
  preserve the existing `/etc/wsl.conf` while configuring it, and manage Docker through systemd after restarting.

The [Docker daemon startup guide](https://docs.docker.com/engine/daemon/start/) is authoritative for startup methods.
The default DB storage location is `/var/lib/docker`; preserve existing daemon settings and use durable
storage for databases.

<a id="docker-ready"></a>

#### Common completion check: the exact session that will run the installer


Run the following checks in a fresh, non-root user shell and in the agent session
that will run the installer.

```bash
id -u
id -g
id -g "$(id -un)"
id -G
id -nG
docker info --format 'daemon={{.ID}} root={{.DockerRootDir}}'
docker compose version
```

The two `id -g` outputs must match, and `docker` must be a supplementary group in
the current session. On the Desktop path, if socket access does not require the
`docker` group, successful Docker commands in a non-root session with its original
primary group are sufficient.

Continue only when **both Docker commands succeed**. `docker --version` checks
only that the client exists. Success with `sudo docker info`, or a group listed
only by `id username`, does not demonstrate access from the current agent. For
`permission denied`, check the groups and socket permissions in the current
session. For `Cannot connect`, check the selected context and whether the daemon
is running. For Compose, check either Desktop's WSL integration or the package
that matches your Path B installation.

`Daemon has completed initialization` and `API listen` confirm daemon startup.
Use the two Docker commands above to confirm normal user access and Compose, and
check the separate empty database and port requirements in §1 for a new build.
`--preview` can inspect scope and resources before Docker is connected. Passing a
preview does not mean Docker is ready.

The installer does not install Docker, change groups, or start the daemon. If
`doctor` reports a daemon failure or the smoke test reports
`fresh Docker namespace required`, first run the same `docker info` in **the
session that reported the error**. Inspect the named resources with
`docker container inspect <name>` and `docker volume inspect <name>` to tell a
permission problem from existing resources, then compare the results with the
empty database and port requirements in §1.

### 2.3 Check resources and storage

| Item | Baseline and how to check |
|---|---|
| Python | Verified with 3.10.12. The installer targets 3.10 by default. Select it with `PYTHON=python3.10`. Use `ALLOW_UNTESTED_PYTHON=1` only to test a different version. Versions below 3.10 are unsupported. |
| GPU | Embedding was measured on CPU and on an RTX 5070 Ti with 16 GiB. Check the GPU with `nvidia-smi` and doctor, and see the driver requirement below. |
| RAM and VRAM | Check available memory on the host and in WSL and Docker. Monitor usage and remaining headroom while processing the selected materials. |
| Measured package and model sizes | A fresh CPU-only Python 3.10.12 environment verified 28 pinned packages and their dependencies. The 76 downloaded wheels totaled 337,614,717 bytes, and 77 packages were installed including pip. The virtual environment, wheels, and pip cache together occupied about 1.86 GB on disk. A separate check measured the 10 pinned BGE-M3 files at 2,293,315,801 bytes, or about 2.29 GB. Original documents, Docker images, and databases require additional space. |
| First smoke test | The `--smoke` procedure in §5.1 uses a fixed representative sample covering TS, meetings, contributions, CR, TR, and email. Choose a separate scope for actual work in §5.2. |

In a **corporate WSL2 installation** without systemd, the user started the Docker daemon manually
with proxy settings and included `localhost,127.0.0.1` in `no_proxy` (§4.1). Both the smoke test
and a single-TS build passed. The CPU build used an explicit `SPECTRA_GPU_REST=0`, now the CPU default.
The environment lacked a PDF renderer, so the user could not check equations and tables visually.
Use a PDF viewer or `pdftoppm` for that check.

GPU use requires a driver that supports the CUDA 13.0 build of the default torch
wheel. On Windows, follow the NVIDIA Windows driver and WSL kernel requirements
in [Docker GPU support](https://docs.docker.com/desktop/features/gpu/). CPU
operation is available without a GPU. Measure CPU processing time for your selected materials
on the PC or server you will use.

**Select `--profile cpu` to run on CPU.** It uses an official CPU-only torch wheel
and shares the other pinned package versions with the GPU profile. The supported
environment is CPython 3.10 on Linux x86_64 with glibc 2.28 or later. The CPU
profile installs under `scripts/common/bootstrap/.venv-cpu`; the GPU environment
uses `scripts/common/bootstrap/.venv`. The CPU profile refuses environments with CUDA dependencies mixed
in and uses the CPU device. Use `--allow-cpu` to permit a CPU smoke test within an
existing GPU package environment.

<a id="installation-target"></a>

**Choose `--target` for the machine running the installer.** Keep the same target, profile, and
resource limits for preview, preparation, execution, and resume.

| Where you run the installer | Options |
|---|---|
| Personal PC | `--target pc` defaults to CPU in a fresh environment. You can specify `--profile` or reuse an existing environment's profile. |
| Allocated server | Run `--target server` in the isolated environment on that server. Starting with `--preview`, specify `--profile cpu` or `--profile gpu` and positive values for both `--max-new-gb` and `--min-memory-gb`. You may also set `--min-free-gb`. |

Omitting `--target` preserves the previous behavior. The installer checks `--profile`, then
`SPECTRA_INSTALL_PROFILE`, then the active or sole existing environment. A fresh installation
with no target or profile defaults to GPU.

If the smoke sample lacks evidence for your question, [select the missing materials](#bounded-examples).
Include the virtual environment, model, download cache, temporary extracted files, Docker images,
and databases in your disk budget alongside the originals. Use the storage and processing time
you measure on the first run to decide how much to add next.

Create a work directory on the WSL Linux filesystem, such as `~/work`. Read an
archive downloaded in Windows from `/mnt/c/...` but extract it into that Linux
directory. Use the commands below to distinguish the build location from the
Windows download folder.

```bash
mkdir -p ~/work
cd ~/work
df -h .
free -h
nproc
docker info --format '{{.DockerRootDir}}'
```

Check the disk space for both the WSL Ubuntu work directory and the data volume
of the selected daemon. On Desktop, check where its Windows data disk lives.
With an Engine inside WSL, check free space on the Linux filesystem containing
the `DockerRootDir` reported above. `free -h` shows the memory visible to Linux
or WSL. It may differ from how much Windows, WSL, or Docker has actually been
allocated, or from the share reserved for this job on a shared server. Check host
usage, administrator settings, and available container limits together. To choose
a time, RAM, and disk budget for the job, follow the
[resource budget guide](internal_agent_workflow.md#resource-budget).

**Before starting services or bulk loading:** Running Neo4j for several working
groups, duplicate Qdrant instances, ingestion, and embedding at the same time
adds to total memory use. Check Task Manager in Windows and
`free -h`, `/proc/pressure/memory`, `docker ps -a`, and
`docker stats --no-stream` in WSL. Check limits for each process and container as
well as system-wide free memory. A single snapshot of free memory does not predict
the next job's usage.

Use only **Neo4j for the selected working group and the one Qdrant instance shared
among working groups** as needed for the current stage. Check Neo4j against its
registered container names, ports, and volumes, and Qdrant against its shared
Compose configuration. Start with a small meeting or document selection and run
one batch at a time. Recheck capacity and pressure between stages. If headroom
drops, responses stall, or processes repeatedly stop, pause additional starts or
loads and reduce concurrency. After verifying, stop only temporary services you
started. Preserve existing databases and persistent volumes. For Neo4j, allow 60
seconds for a graceful stop. Replace the container name in this example with the
one started for this task.

```bash
NEO_CONTAINER='neo4j-container-started-for-this-task'
docker stop -t 60 "$NEO_CONTAINER"
docker inspect --format '{{json .State}}' "$NEO_CONTAINER"
docker logs --tail 50 "$NEO_CONTAINER"
```

Confirm both `Stopped.` in the logs and `ExitCode=0`. Docker can force a
shutdown when the stop grace period expires
([Docker stop command](https://docs.docker.com/reference/cli/docker/container/stop/)).
Exit code 137 alone does not establish that the system ran out of memory. If it
occurred just after a stop, also inspect `.State.OOMKilled` and the exit logs. If
the database still has not stopped cleanly after 60 seconds, check whether bulk
ingestion is still active and review available resources before adjusting the
next grace period. Keep the volume. See
[memory and service checks](internal_agent_workflow.md#resource-safe-execution)
for the detailed procedure, including per-command checks for Claude Code, Codex,
and their subagents.

If a process is `Killed` or exits with code 137 due to memory pressure, check the
stage log and memory usage in Windows and WSL. Then adjust the allocation allowed
for the job or the relevant batch and worker settings. Measure a small job first
and expand from there.

For smoke tests, partial builds, or an unspecified scope, the disk `WARN` in `doctor` shows current
free space. Peak usage is still unknown. Compare actual disk use with your budget and check
available RAM under `[memory]`.

Prepare Python and the packages through the installer and set `PY` to the absolute
path of that virtual environment's Python. Before downloading the pinned model, check the smoke environment locally.

```bash
"$PY" -B scripts/common/bootstrap/doctor.py --no-network --smoke --plan
```

`--no-network` skips external connectivity checks. With `--plan`, a missing model in the
cache produces a `WARN`. After downloading the model, repeat the command without `--plan`.
A missing model then produces a `FAIL`. Neither check downloads the model.

The `--smoke` option checks the sample even if a work scope has already been saved.
This command checks the environment. Run the actual smoke build
through the installer in §5.1.

<a id="release-source"></a>

## 3. Obtain the distribution and enter its repository root

Get the source from the public Git repository, your company's Git repository,
or a distribution archive. Each installation retrieves its own original
files and models and builds its own databases. The manifest lists the distributed files.

**For the public repository**, run `git clone https://github.com/spectra-ontology/spectra.git`
in an Ubuntu terminal, then `cd spectra`. Continue with [file verification in §3.3](#release-source-check).
For a company-managed copy, get the URL and access from the deployment owner. Use
any branch or tag specified in the announcement.

### 3.1 If you received an archive

Obtain the matching `.sha256` file with the archive. Replace the Windows account
component in the example path with your actual download location. Use a new
`spectra-install` directory.

```bash
SPECTRA_DELIVERY_DIR='/mnt/c/Users/<WINDOWS_ACCOUNT>/Downloads'
(cd "$SPECTRA_DELIVERY_DIR" && sha256sum -c spectra-internal.tar.gz.sha256) || exit 1
mkdir -p ~/work && cd ~/work || exit 1
mkdir spectra-install || exit 1
tar -xzf "$SPECTRA_DELIVERY_DIR/spectra-internal.tar.gz" -C spectra-install || exit 1
cd spectra-install/spectra || exit 1
pwd
test -e .git && test -f scripts/common/bootstrap/install.sh || exit 1
```

Wait for `OK` from the checksum check before extracting. If the delivered
archive has a different name, use that archive and its matching checksum file
together. The `.git` within the archive is a valid empty Git repository, without
development history, commits, or remotes. Keep the directory intact, including
hidden files and empty directories. If verification, extraction, or a directory
change fails, stop in that shell. Resolve the problem and start from a new empty
directory rather than reusing the failed installation directory.

### 3.2 If you received an internal Git URL

Authenticate Git as an account with read access to the private repository. Use
the supplied company Git URL. If you already have the specified release
checked out, start from that directory. If you encounter a permissions error,
check access to the same repository in a browser and WSL Git authentication
using the same account. For GitHub HTTPS, use a company-approved credential
helper or access token. Keep tokens out of clone URLs and shell history. If the
repository moved to an organization using SSO, also check whether it authorized
your token or SSH key. Follow
[GitHub authentication guidance](https://docs.github.com/en/get-started/git-basics/about-remote-repositories),
then clone to `~/work` directly in an Ubuntu terminal. Choose an unused
`SPECTRA_INSTALL_DIR`. The old checkout's local commits, configuration, and run
outputs remain in that checkout while a new release is cloned.

```bash
SPECTRA_REPO_URL=''             # Enter the internal Git URL you received
SPECTRA_RELEASE_REF=''          # Enter the assigned branch or tag, or leave empty for the default branch
SPECTRA_INSTALL_DIR='spectra-release'
: "${SPECTRA_REPO_URL:?Enter the internal Git URL}"
mkdir -p ~/work && cd ~/work || exit 1
if [ -e "$SPECTRA_INSTALL_DIR" ] || [ -L "$SPECTRA_INSTALL_DIR" ]; then
  printf 'Choose an unused directory name. The current name is %s.\n' "$SPECTRA_INSTALL_DIR" >&2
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

An ordinary ZIP download from the web may omit `.git`. Use `git clone` or the
verified installation archive supplied by the deployment owner. Follow your
company's repository policy for Git authentication.

<a id="release-source-check"></a>

### 3.3 Verify the distributed files through the installer

From the root of the supplied distribution, run the
[smoke preview in §5.1](#51-verify-a-small-build-with-representative-data). It checks the
installed file paths, sizes, and contents against the distribution manifest
without writing to disk. After a successful preview, proceed with the smoke test
from the same directory.

If a file does not match, check the repository and file path reported. For Git
copies, use `git rev-parse --short HEAD` and
`git status --short --untracked-files=no` to check the release and local changes.
If there are edits, missing files, or line-ending conversions, preserve the
existing directory and obtain a new copy in a fresh directory. Use the
[public clone command in §3](#release-source) or the [internal Git command in §3.2](#32-if-you-received-an-internal-git-url).
Specify the branch or tag if the same release is required. For an archive,
extract it into a new directory as in [§3.1](#31-if-you-received-an-archive). Rerun
preview there. If the same file still fails in a clean copy, send the deployment
owner the branch or tag, commit ID, and path reported in the error.

## 4. Prepare network access, CA trust, and the approved CLI option

Prepare connectivity for downloads and, when applicable, for the approved agent.
A certificate authority (CA) issues and validates TLS certificates. If company
infrastructure intercepts TLS, configure trust for its CA. If a proxy is
required, configure external connections separately from local database access.

### 4.1 Network destinations and proxy

| Destination | Use |
|---|---|
| `www.3gpp.org` | Official meeting materials, TS, TR, and CR originals |
| `portal.3gpp.org` | Official release and CR lists |
| `list.etsi.org` | Email archives and message bodies, plus actual attachment destinations |
| `pypi.org`, `files.pythonhosted.org`, or an internal package repository | Pinned Python packages and transitive dependencies |
| `download.pytorch.org`, `download-r2.pytorch.org` | PyTorch wheels pinned for the CPU profile |
| `huggingface.co` and the file hosts it redirects to | First download of the pinned `BAAI/bge-m3` model |
| Ubuntu package repositories or an internal mirror | OS utilities and `docker.io` and `docker-compose-v2` for Path B |
| `download.docker.com` | Packages when installing Engine from Docker's official repository. If blocked, use the Ubuntu repository on Path B in §2.2. |
| `get.docker.com` | Docker's convenience installer. The Ubuntu repository path in this guide does not use it. |
| Docker Hub | Digest-pinned Neo4j 5.26.0 and Qdrant 1.16.3 images |
| The approved agent service | Authentication and automatic delegation through the separate CLI, including tasks such as reports |

Ensure that the selected data, packages, and model can be downloaded. If you
choose separate automated calls, confirm that the CLI can reach its service too.
After downloading the weights, the PC computes embeddings locally. Installation
does not require an external embedding API or an OpenRouter key. `doctor.py`
checks the source sites needed by the saved scope, or the common setup sites if
no scope has been saved. `doctor.py --smoke` also checks a representative 3GPP
meeting directory listing with the same HTTP GET as the Phase-10 collector. A
success applies to that listing. The collection stages check the remaining
originals and lists. `--no-network` skips external connectivity checks,
including the listing.

Prepare the packages, proxy, and §4.2 CA setup, then change to the distribution
root in the WSL terminal that will run the installation. The command below
accesses the meeting listing. The `--plan` option to `doctor.py` warns if the
model is missing rather than downloading it.

```bash
PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python" # GPU profile uses scripts/common/bootstrap/.venv/bin/python
"$PY" -B scripts/common/bootstrap/doctor.py --smoke --plan
```

The Python collectors for 3GPP and ETSI share the User-Agent `SPECTRA/1.0`. Only if
your company has specified a separate identification label, use
`SPECTRA_HTTP_USER_AGENT="SPECTRA/1.0 (approved-label)"` in the repository root's
`.env` or shell environment. The label in parentheses accepts 1 to 40 ASCII
letters, numbers, dots, underscores, or hyphens. Prefix the assignment with
`export` when setting it in the shell. A shell value takes precedence over the
file. An invalid format stops the installer without displaying the value.
Continue to use company-approved proxy authentication and TLS verification
regardless of this option.

Set the following proxy variables to the actual address only if the network
requires them. A network without a proxy needs no new proxy values.

```bash
export http_proxy='http://proxy-host:port'
export https_proxy='http://proxy-host:port'
export no_proxy="localhost,127.0.0.1${no_proxy:+,${no_proxy}}${NO_PROXY:+,${NO_PROXY}}"
export NO_PROXY="$no_proxy"
```

Preserve existing company exclusions in `no_proxy` and `NO_PROXY`, and add
`localhost,127.0.0.1`. Set both variables to the same value to avoid precedence
differences between clients. This keeps local Qdrant and Neo4j traffic out of
the company proxy. The Docker daemon, not the Docker client, downloads images,
so configure its proxy separately. Follow
[Desktop proxy settings](https://docs.docker.com/desktop/settings-and-maintenance/settings/#proxies)
for Desktop, or [daemon proxy settings](https://docs.docker.com/engine/daemon/proxy/)
for Engine. Apply the rest of this procedure **after installing a regular
(rootful) Engine** on Path B in §2.2. Check and preserve any existing
`daemon.json`, service drop-ins, or start options. Daemon settings and CLI
proxy flags take precedence over environment variables. Do not configure
conflicting values. A shell export does not automatically propagate to
`sudo dockerd` or a systemd service. Installing Docker from Ubuntu's repositories
still requires a separate download of the images from Docker Hub.

**systemd service.** The user edits the following file and merges the approved
values with existing settings.

```bash
sudo mkdir -p /etc/systemd/system/docker.service.d
sudoedit /etc/systemd/system/docker.service.d/http-proxy.conf
```

Replace the values in angle brackets with the approved values. This is a
systemd file, not a shell, so shell variables will not expand. Include both the
existing company exclusion list and `localhost,127.0.0.1` in `NO_PROXY`.

```ini
[Service]
Environment="HTTP_PROXY=<approved-HTTP-proxy-URL>"
Environment="HTTPS_PROXY=<approved-HTTPS-proxy-URL>"
Environment="NO_PROXY=<existing-company-exclusions,localhost,127.0.0.1>"
```

Keep passwords and tokens in proxy URLs out of chat, run records, and Git. If
the network requires authentication, use the method your administrator approves.
The file and the service environment may contain sensitive values. Do not share
their unredacted output. Follow the
[official escaping rules](https://docs.docker.com/engine/daemon/proxy/#systemd-unit-file),
such as writing `%%` for a percent sign in a URL in systemd.

A restart can affect other containers and work on that daemon. The user verifies
that this is the intended WSL Engine and that its work can be interrupted
before running the following. Leave Desktop and any other daemons unchanged.

```bash
sudo systemctl daemon-reload
sudo systemctl restart docker
```

**Manual startup without systemd.** Check the context, `DOCKER_HOST`, and
`pgrep -a -x dockerd` as in §2.2 to identify your daemon and avoid a duplicate
start. If a daemon is already running, the user checks which services a stop
would affect. For a foreground process, request a graceful shutdown with Ctrl+C
in the startup terminal. For an existing background process, the administrator
sends SIGTERM to the confirmed PID. Review the stop logs and
`pgrep -a -x dockerd` again. Restart only after the selected PID has disappeared.
If it remains, wait or hand the issue to the administrator. Identify any other
daemon and leave it running for its intended role. Do not start a new daemon during
shutdown against the same socket, PID file, or data path. If you cannot verify
the management method and PID, involve the administrator instead of killing all
processes or automatically removing a stale PID file.

On a network that needs a proxy, explicitly pass the approved `http_proxy`,
`https_proxy`, and `no_proxy` from §4.1 in the **same separate Ubuntu terminal**.
Because a URL with credentials can appear in the process arguments, use the
administrator's approved authentication method rather than putting one in this
example.

```bash
if pgrep -a -x dockerd; then
  printf '%s\n' 'The previous dockerd has not exited. Check its PID and shutdown logs before restarting.'
else
  sudo env HTTP_PROXY="${http_proxy:?Set the HTTP proxy from section 4.1 first}" \
    HTTPS_PROXY="${https_proxy:?Set the HTTPS proxy from section 4.1 first}" \
    NO_PROXY="${no_proxy:?Set the proxy exclusions from section 4.1 first}" dockerd
fi
```

Leave that terminal open so the daemon stays in the **foreground**. Run the
installer and agent in another non-root terminal. On a network without a proxy,
use `sudo dockerd` from §2.2 instead. Do not start a foreground daemon alongside
an existing background instance. If the network also needs a CA, prepare §4.2
so you can make both changes with one restart. Finally, run the
[common Docker completion check](#docker-ready) in the actual installation
session.

### 4.2 Add the company CA to the trust store

If the company intercepts TLS, the user adds the CA provided by its
administrator to Ubuntu's trust store and to the trust configuration of the
selected Docker daemon. The following example assumes one PEM certificate
delivered as a `.crt` file. Substitute the actual path. Do not put a private key
in this location.

```bash
sudo cp /actual/path/company-ca.crt /usr/local/share/ca-certificates/company-ca.crt
sudo update-ca-certificates
export REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
export PIP_CERT=/etc/ssl/certs/ca-certificates.crt
```

`requests` uses `REQUESTS_CA_BUNDLE` or `CURL_CA_BUNDLE`, pip uses `PIP_CERT`,
and urllib and httpx use `SSL_CERT_FILE`. The installer honors explicit
configuration and defaults to Ubuntu's system CA store. It also passes the
specified public CA bundle to `aria2c`. Configuration that disables TLS
verification is rejected.

For certificate errors in npm or other Node.js tools, see
[additional CAs in Node.js](https://nodejs.org/learn/http/enterprise-network-configuration#adding-additional-ca-certificates)
separately from the Python settings above. On Ubuntu with the company CA already
installed, `export NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt` sets
the public certificate bundle. Set it before starting the Node process.

Prepare CA trust for image downloads **before the daemon connects to the
registry**. Docker Desktop uses its own settings and the Windows trust store
described in [host CA configuration](https://docs.docker.com/engine/network/ca-certs/).
Installing a CA only in WSL Ubuntu does not change Docker Desktop's trust.

A WSL2 Engine uses the system CA store in **the Ubuntu instance that runs the
daemon**. The `.crt` registration above follows
[Ubuntu's official procedure](https://documentation.ubuntu.com/server/how-to/security/install-a-root-ca-certificate-in-the-trust-store/).
Linux Engine merges registry CAs with system CAs. A company CA already trusted
by the system does not need to be copied into every registry directory.
If a specific private registry requires its own CA, the administrator follows
[per-registry certificate configuration](https://docs.docker.com/engine/security/certificates/).

For a regular Engine, the directory is
`/etc/docker/certs.d/<registry-host[:port]>/`. Omit the port from the directory
name for standard HTTPS on 443. Include a different port if you explicitly use
one. Use the actual registry hostname confirmed by the administrator rather than
hard-coding a company address in the example. The CA is a PEM file with a
`.crt` extension, such as `ca.crt`. A client certificate instead has a `.cert`
extension. Do not copy a private key you received with the company CA as if it
were a CA file. Applications inside a container may need separate trust
configuration in the image or container for their own HTTPS connections.

To apply a CA change to the daemon, the user checks which services would be
affected as in §4.1, then restarts using the selected launch method. Setting CA
variables only in the shell does not change the daemon's trust. After restart,
run the [common Docker completion check](#docker-ready) as a normal user in the
installation session and confirm that the installer can download its
digest-pinned images. For certificate errors, have the administrator confirm the
approved CA, address, and trust path. Keep TLS verification enabled and do not
create a substitute certificate.

#### Optional early check for the pinned image downloads

`TLS handshake timeout` alone does not establish that the CA is wrong or that
the company enforces a fixed time limit. Even with a valid proxy and CA, a
delayed initial connection may succeed on the next attempt. Check whether the
error is specifically certificate validation or a connection timeout. If it is
a connection delay, **retry once with the same pinned digest** to determine
whether it persists. If it repeats, have the administrator check the selected
daemon's proxy, CA, network access, and exact error. Keep the pinned image and
certificate checks unchanged.

To prefetch the images, run the following from the repository root as a normal
user after preparing §4.1 and §4.2. It does not start database containers. It
downloads only the pinned **Neo4j and Qdrant images** from
`images.lock.json`. Run it when you intend to download, since it uses network
and disk resources.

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

If a download fails, the command stops at that image. If you retry once because
of a temporary connection delay, retain the same lock file. The explicit image
pull during Neo4j volume preparation automatically retries transient network
errors once after two seconds. Qdrant Compose does not use that automatic
retry, so use the prefetch check above to retry the Qdrant download separately.
If you already retried the same image once, investigate the remaining error
before trying again.

<a id="43-승인-cli를-준비한다"></a>

### 4.3 Distinguish the current agent session from a separate CLI

For a standard installation and local build, the agent in the current Claude
Code or Codex session, for example in VS Code, reads the repository and runs the
commands. The company administrator provides the network, CA, and account
policies. Follow [the division of responsibilities in §2.2](#22-connect-docker)
for preparation that requires elevated permissions.

| Task | How to run it |
|---|---|
| `--preview`, `--plan`, bounded data builds, and `--smoke` | Run the local commands from the current session. There are zero separate agent CLI calls. |
| Impact and WorkItem judgments for full TR processing | Validate and accept the outputs of [evidence-pack preparation and independent review](internal_agent_guide.md#tr-evidence-packet), or automate preparation and review with the approved CLI. |
| Reports, answer maintenance, and condition diagnosis | The current session reads the prepared inputs and writes a response file. See the [agent guide](internal_agent_guide.md) for the scripts' verification and resume paths. |
| Optional automated delegation | Configure JSON integration with a separate CLI or task-mode integration for the entire job. |

#### Settings for a separate CLI

For tasks you choose to automate, install and authenticate the company-approved
Claude Code or Codex CLI in Ubuntu. An installed SDK or a working IDE session
does not demonstrate a separately installed and authenticated CLI. If the build
needs automated calls, use the installer's `--agent claude` or `--agent codex`
to choose built-in integration. Precedence is **an explicit `--agent`, the
`SPECTRA_AGENT_RUNNER_CONFIG` environment variable, then the same key in the
repository root's `.env`**. The chosen configuration is used at stages that
need judgments. Leave out `--agent` to retain a custom runner configuration.
The built-in files are
`scripts/common/bootstrap/config/approved_agent_claude_json.json` and
`approved_agent_codex_json.json`. Their `argv` defines the executable,
arguments, and JSON response mode.

Follow company guidance to install the CLI.
[Claude Code's official setup guide](https://code.claude.com/docs/en/setup#install-with-npm)
currently requires Node.js 22 or later for its npm path. The native installer
does not use a separate Node.js installation. Check the requirements for your
CLI version. Use [§4.1](#41-network-destinations-and-proxy) for the company proxy and
`no_proxy`, and [§4.2](#42-add-the-company-ca-to-the-trust-store) for the company and
additional Node.js CAs. §4.1 also covers the separate Docker daemon proxy.
For package Range request errors, see [§10.1](#wheel-full-download).

`PYTHON=python3.10` selects the Python executable for the installer. Set other
variables according to their purpose.

| Environment variable | When to use it |
|---|---|
| `SPECTRA_AGENT_RUNNER_CONFIG` | The **path to a JSON file** for standalone doctor checks or custom integration. The file contains `{"argv": [...]}`. Do not put the JSON text in the environment variable. The installer's `--agent` selects the built-in file automatically. |
| `SPECTRA_AGENT_MODEL` | Passes the actual company-approved model ID as `--model` to Claude or Codex. The organization's access policies still apply. |
| `SPECTRA_AGENT_PROBE_BUDGET_SECONDS` | Adjusts the wait budget when you have confirmed slow responses. The total default is 180 seconds, with a range of 1 to 3600 seconds. For example, use `export SPECTRA_AGENT_PROBE_BUDGET_SECONDS=300`. |

If you omit the model variable, the CLI uses its existing model configuration.
The probe budget is for doctor's connectivity check, not the task timeout.

#### Verify the configuration and test the connection

From the repository root, check the location and version of the CLI you will
use separately and then run the readiness check. For Codex, replace `claude`
with `codex` and select `approved_agent_codex_json.json`.

```bash
command -v claude
claude --version
SPECTRA_AGENT_RUNNER_CONFIG="$PWD/scripts/common/bootstrap/config/approved_agent_claude_json.json" \
  python3.10 -B scripts/common/bootstrap/doctor.py --agent-only --probe-agent
```

Success means both `승인 CLI 설정` (approved CLI configuration) and
`승인 CLI 실제 연결` (approved CLI connection) show `OK`, the summary shows
`FAIL 0`, and the command exits with code `0`. The connection check requests a
JSON object with `ready=true`, without running tools. Check the ability to
write files, run commands, or access databases separately on a first task.
See the [agent guide](internal_agent_guide.md#connect-an-approved-cli) for the JSON and
task integrations and organization-specific tool policies.

<a id="agent-connection-recovery"></a>

#### Diagnose a connection failure and retry

Distinguish the separate CLI or adapter result from that of the current VS
Code session. Check the failure stage, the runner's exit code, and the actual
CLI exit code.

| Check result | Next action |
|---|---|
| CLI path or version check failed | Check installation and `PATH` in the same Ubuntu terminal. |
| `승인 CLI 설정 FAIL` | Check the selected JSON path, executable or adapter path in `argv`, and `--mode json`. |
| `cli_usage` | Compare the installed CLI version and integration flags using the actual CLI's `--version` and `--help`. |
| `nested_session` | Check restrictions on creating a separate child CLI session and the company policy. |
| `local_process` | Check the current terminal's `PATH`, runner path, and local file permissions. |
| `configuration` | Check what was passed in and the selected model configuration. |
| `auth` | Check CLI sign-in, company account, organization, and model access. |
| `tls` | Check the CA configuration in §4.2 and the certificate settings the CLI uses. |
| `network` or `network_transient` | Check proxy, exclusion domains, DNS, and access from the same session. For a transient network error, investigate if the automatic single retry also fails. |
| `timeout` | Check real connectivity and latency, then adjust the probe budget if needed. |
| `unknown` | The available output did not match a known category. Narrow the cause with a direct CLI check described below. |
| `response` or a response JSON error | Check the JSON response contract for the call. Doctor's readiness check requires an object containing `ready=true`. |

If you still cannot classify the cause, run the approved CLI directly from
**the same Ubuntu terminal, account, and model** to check a minimal readiness
request locally. If you set `SPECTRA_AGENT_MODEL`, supply the same `--model`
value. If direct execution works and doctor fails, compare the integration's
arguments and JSON response with the organization-specific tool and automation
requirements in [organization-specific configuration](internal_agent_guide.md#organization-specific-cli-configuration).
Report the failure classification, command, and exit code in any shared
diagnostic. Leave out account secrets, tokens, and certificate private keys.

A final `FAIL` from the separate CLI check yields exit code `1`. If a tool
screen shows `0`, inspect the original command's exit code directly and
distinguish it from the last command in a pipeline or wrapper. Check the general
environment and `--plan` output separately from the CLI connection. If a
judgment stage that requires automation fails, check its configuration and log,
then retry the same scope and stage as described in [§8](#8-stop-recover-and-resume).

## 5. Smoke testing and choosing a build scope

The smoke test verifies downloading, parsing, the KG, vector search, and the
update workflow with representative data. A work build prepares the selected
materials on your own PC or an allocated server. The
two paths are connected as follows.

```mermaid
flowchart TD
  A["Sections 1–4: Prepare the PC,<br/>source code, and connectivity"] --> B["Section 5.1: Smoke test<br/>with representative data"]
  B --> C{"Do you have the sources<br/>for your first question?"}
  C -->|Yes| I["Use the manual to run<br/>your first work task"]
  C -->|Need more| D["Section 5.2: Select materials<br/>and a separate empty database"]
  D --> E["Section 6: Prepare installation and review the plan"]
  E --> F["Section 5.3: Prepare local<br/>review inputs where needed"]
  F --> G["Section 7: Run the build"]
  G --> H["Section 9: Verify CQs, KG, and search<br/>for the selected scope"]
  H --> I
```

*Start with a small input to verify the workflow, then use a separate empty
database for the work build.*

If you intend to review E5 email questions, prepare E0 reception and
normalization and the review inputs in §5.3 before the initial build. Do not
create bootstrap execution state before finishing that preparation.

<a id="51-공식-ts-한-개로-처음-검증한다"></a>

### 5.1 Verify a small build with representative data

**Preparation.** You can preview the smoke test from the repository root once
Python 3.10 is ready, even before Docker is connected. Before the actual smoke
test, prepare the PC, source, and network, and run the
[common Docker completion check](#docker-ready) in **the session that will run the
installer**. The separate CLI settings in §4.3 apply only to work where you chose
automated delegation. If Docker access requires a supplementary group and the current session lacks it,
complete [the new-login and UID/GID check in §2.2](#docker-group-session) and start the agent in that session.

`--smoke` obtains small, fixed inputs for a TS, a meeting list,
a final meeting report, a TDoc, a CR, a TR, and an email. It connects the
production parsers and loaders, local BGE-M3, Neo4j, and Qdrant. It verifies the
initial build, a Phase-10 meeting update, and a Phase-11 TS update in sequence
in the same isolated environment. The inputs and maximum download sizes are
defined in `scripts/common/bootstrap/config/smoke_manifest.json`. Phase-1 through
Phase-11 here describes **representative verification coverage**, not a complete
working-group build or verification of all CQs. Preserve `scope.json` and
`state.json` from any work scope. There is no need to delete them to run smoke.

| Representative input | What is verified |
|---|---|
| One TS, 38.211 v19.5.0 | TS structure, JSON-LD, Spec hub, text chunks, and local vector retrieval |
| RAN1#115 meeting listing and one TDoc | Distinguishes the meeting list metadata from the contribution contents and links the Phase-1 KG to the Phase-6 VDB |
| One final report from that meeting | Decision extraction and the Phase-2 KG |
| One CR pack and one TR, 38.867 v18.0.0 | CR structure and chunks, plus TR metadata, chunks, and release-scoped points |
| One RAN1 email | Download, normalization, email KG and VDB, document-link prerequisites and metrics, and retrieval over stored vectors |

<a id="smoke-phase-coverage"></a>

**Representative Phase-1 to Phase-11 verification.** Match the execution IDs
below to the entries in `steps` in `result.json` and to their logs.
`phase_coverage` summarizes required steps and evidence per phase. In
`--smoke --preview` or `--smoke --plan`, `PLANNED` means a prepared plan.
`PENDING` during execution means the step is unfinished. `PASS` and `FAIL`
are verdicts on execution and evidence for that representative path. The
default profile selects all the stages below. A customized profile reports any
omitted data families as `selected: false` and `status: NOT_SELECTED`.
Interpret completion against the selected scope.

| Stage | Representative execution IDs | Evidence and scope |
|---|---|---|
| Phase-1 | `reference-jsonld`, `infra.neo4j`, `graph-ready`, `reference-identities`, `formal.p0.inputs`, `formal.p1.jsonld`, `formal.p1.load` | The standard generator and loader process Spec and Release from the TS cover, and meeting and TDoc metadata from the official listing. Verify that the selected TDoc number appears in the listing JSON-LD. |
| Phase-2 | `formal.p2.parse`, `formal.p2.jsonld`, `formal.p2.load.decisions`, `formal.p2.load.roles`, `formal.p2.load.embedded` | Parse decisions, roles, and embedded items in the final report and put them in JSON-LD and the KG. Check the counts from the original and the links to the meeting. |
| Phase-3 | `p3.parse`, `p3.jsonld`, `p3.jsonld.validate`, `p3.shacl`, `p3.load`, `graph-contract` | Check TS 38.211 v19.5.0 structure, clauses, JSON-LD, and SHACL, and the actual links from a Spec version to the Spec hub and Release. |
| Phase-4 | `formal.p4.parse`, `formal.p4.jsonld`, `formal.p4.load` | Check the CR cover, text, JSON-LD, and KG extracted from the official CR pack, including the parsed documents and any errors. |
| Phase-5 | `formal.p5.parse`, `formal.p5.jsonld`, `formal.p5.load` | Check the title, version, scope, document KG, and Release links for TR 38.867. Impact mappings belong to the work path with review inputs. |
| Phase-6 | `formal.p6.parse`, `formal.p6.metadata`, `formal.p6.vectors`, `formal.p6.search` | Check text parsing and KG metadata for the selected TDoc, local embedding, the stored vector count, and KG identity links from search results. |
| Phase-7 | `p7-parse`, `infra.qdrant`, `p7.embed`, `p7.check.text`, `p7.check.kg`, `p7.check.relevance` | Verify TS chunks, local vectors, links to the original and KG, and retrieval relevance for a fixed query. |
| Phase-8 | `formal.p8.parse`, `formal.p8.vectors`, `formal.p8.search-cache`, `formal.p8.search` | Check CR chunks, search cache, stored vectors, and links from actual results to CR identities in the KG. |
| Phase-9 | `formal.p9.parse`, `formal.p9.vectors`, `formal.p9.search`, `formal.p9.releases.parse`, `formal.p9.releases.load`, `formal.p9.releases.check` | Check TR text, links from results to KG identities, and grouping and stored payloads for one Rel-18 edition. Assess quality across releases separately in the work scope. |
| Phase-10 | `updates.prepare`, `updates.p10.collect`, `updates.p10.complete`, `updates.p10.evidence` | Check Tasks 1–4 of the standard meeting-update CLI, completion history, SHA for selected files, and post-update CQs. The selected download is one meeting listing, one final report, and one TDoc. |
| Phase-11 | `updates.p11.ts.complete`, `updates.p11.ts.evidence` | Check TS-0 through TS-3 in the standard TS update CLI, including the pinned version's download SHA, TS KG and text VDB, entity synchronization, completion history, and post-update TS CQs. Verify CR and TR updates and impact judgments separately in the work paths with their prerequisites and approvals. |
| Email E0–E5 | `email.source`, `email.normalize`, `email.kg`, `email.vectors`, `email.anchors`, `email.health`, `email.injection` | Check download, normalization, email KG and VDB, links, health, and retrieval. E3 is a representative run or component check depending on the number of actual decision inputs. E4 and E5 are reported as `component_only`. |
| Cross-source links | `formal.integration` | After all representative processing and updates, reconcile identities and references in actual parsed artifacts with KG nodes and relationships. |

Read the `scope` in `phase_coverage` together with each
`steps[].evidence`. `representative` means a processing and linkage check for
the sample. `component_only` means a measurement of the specified component.
The original full CQ verdict is recorded separately in evidence such as
`full_cq`. For Phase-10 and Phase-11 CQs, distinguish measurements from
`SKIP` entries. Accept the full work corpus in the corresponding work scope
with its required inputs. The final `formal.integration` reports actual node
and relationship counts and representative connection paths in `checks`, file
paths and SHA for parsed JSON-LD and normalized email in `sources`, and selected
original metadata in `selected_inputs`. Download SHAs are in the preceding
download evidence. `pending` records cross-source links and email anchors that
need further originals or review.

The meeting listing contributes the metadata in the list file. Only the
specified TDoc is downloaded as a full contribution. The semantic E3 email link
generator runs when the TDoc, decision, and TS clause collections are available
and between one and three selected decision inputs exist. Otherwise the
result records the checks actually performed, such as verifying meeting and
agenda identities, alongside the original CQ verdict. E5 measures the number
of expanded links and email retrieval over stored vectors. Use the user manual
next for natural-language questions, answers, and reports via an approved agent.

**On a server**, this example assumes the operator allows 20 GB of disk growth and asks you to leave
5 GB of disk and 2.5 GB of memory available. Substitute the agreed limits.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target server --profile cpu --smoke --preview \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

On the server, replace `--preview` with `--plan` to prepare the environment. After checking the
plan, remove only `--plan` to run the test. Follow the result checks below at each step.

**On a personal PC**, set [resource limits](#resource-limits) even for the first smoke test and pass
the same values to all three commands. Replace the examples with the allowed
disk increase and the free disk and memory headroom to retain. Check actual
usage in the run output. Run the commands **one at a time and check the exit
code and output before continuing**. See
[checking preview results](#preview-results) for the first command.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --profile cpu --smoke --preview \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

After reviewing the preview's scope and resource criteria, prepare the
environment.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --profile cpu --smoke --plan \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

When preparation exits successfully and you have checked the environment, run
the `다음 설치 명령` (next installation command) printed at the end. To run it
with the same flags directly, use:

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --profile cpu --smoke \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

All three commands automatically run
[the distribution file check in §3.3](#release-source-check). The first checks
the source, representative inputs, and resources without writing. The second
first checks the source, then prepares the Python virtual environment (venv),
packages, and `.env`, and prints the fixed-input plan. `writes: 0` and
`network: 0` in its plan JSON are counters for constructing the fixed-input
plan, not for the preparation that precedes it. See
[Task 3 in the deployment readiness guide](internal_deployment_readiness.md#%EC%83%88-%EA%B0%80%EC%83%81%ED%99%98%EA%B2%BD%EC%9D%98-%EC%84%A4%EC%B9%98%ED%86%B5%ED%95%A9-%EA%B2%80%EC%A6%9D)
for the prerequisites and records for first-install verification from an empty
cache. The third command runs with the CPU profile. Substitute
`--profile gpu` in all three commands if the GPU is ready. CPU mode omits the
inter-batch cooldown that lets the GPU cool down. GPU mode keeps the existing
wait ratio.

Local embedding still takes time after the downloads finish. Time varies with
CPU speed. Check the active stage and the per-stage logs in the same run directory.
Phase-7 records initialization, embedding, waits, and upload time separately.
It estimates remaining embedding time for this selection from the volume of
text actually processed and its elapsed time. It does not project a total
finish time including initialization, other steps, and uploads. There is no
confirmed ETA before measurements exist or after a failed batch.

An actual smoke run checks Docker access in the current session before preparing
packages and the model. If access is denied, first check `id -nG` and the fresh
login procedure in §2.2. If the daemon stopped or the context points elsewhere,
restore the connection as described there. `--plan` does not make this preflight
check, so a successful plan does not establish Docker access. During an
execution, the representative meeting listing is checked after package
preparation and before model download and database startup. `--preview` and
`--plan` do not send that listing request. If it blocks execution, follow the
status-specific guidance in [§10](#10-troubleshoot-problems).

The smoke test obtains only the TS ZIP (about 1.25 MB), the remaining formal
material (about 2.85 MB), and two responses for the designated email. See §2 for
the separate initial downloads of packages, the pinned model, and Docker
images. Downloads are restricted to the listed files and message. Full
working-group enumeration and bulk download of meeting contributions are
separate options for work builds.

Use a fresh environment without conflicts on the ports and fixed container
and volume names for Neo4j and Qdrant. Preserve the verification databases for
review and any practice that needs them. `--scope`, `--allow-open`, and
`--retry-step` are for work builds and are not used with `--smoke`.

**Check progress and the result.** Follow the stages in the terminal that started the installer.
After it exits, check `logs/common/bootstrap/smoke-<UTC-timestamp>/result.json`. A failure while preparing
the virtual environment, packages, the meeting-listing preflight, or model may
occur before this file exists. In that case, check the terminal for the
preparation error. In the JSON, check `status`, the pinned inputs' URLs and
SHAs, actual exits in `steps`, and `original_gates` and `bounded_gates`. The
original gates are the JSON-LD, full-text, and KG-linkage checks. The bounded
gates record the JSON-LD value and Spec hub check `p3.shacl`, the database
linkage check `graph-contract`, and the retrieval relevance check
`p7.check.relevance`.

The smoke workflow uses the actual Phase-1 reference generator and production
loader to turn the TS cover's specification and release into `specs.jsonld`
and `releases.jsonld`. It then applies the standard Phase-1 generator and loader
to the actual meeting list and processes the selected contribution contents
separately. Read `phase_coverage` and each `steps[].evidence` for executed
steps, input counts, original functions and CLIs, coverage such as
`component_only`, and the original `full_cq` verdict. `component_only` confirms
that the listed processing and measurement ran. It does not establish
completion of the original full CQ scope.

Before database startup and ingestion, `p3.shacl` checks values, required
properties, and reference representation in the document. It uses the two
original SHACL shapes to verify class, role distinction, specification number,
and release across the real Phase-1 output and the Phase-3 Spec variant.
After ingestion, `graph-contract` queries actual hub and Release identities
and links in the database. See `connected_spec_hubs` in
`source/logs/tsg/RAN/formal/RAN1/phase-3/shacl-local-values.json` for
the shapes applied and counts. Cross-file constraints for other classes are
checked in the full RDF audit and marked with `deferred_constraints` and
`full_shacl_conformance: false` here. Use the top-level `status` in
`result.json` for completion. Even if individual phases all show `PASS`, a
failure in the final integration check (`formal.integration`) yields an
overall `FAIL`. The log for a failed step lives in the same run directory.
Check the evidence and `pending_scope` for each stage to determine full CQ
coverage for email and specification updates.

**Retrieval relevance check.** Compare the top five text results for
`Physical resource blocks and resource element mapping` with TS 38.211
v19.5.0 §4.4.3 (Resource elements) and §4.4.4 (Resource blocks). Their
subclauses count as relevant. Finding at least one of the two clause families
passes with recall of at least 0.5. A reference-only result or an empty result
set does not satisfy this check. Results, the verdict, and label provenance are
in `p7.check.relevance.log` in the same run directory. See the
[chunking and retrieval standards](../../tsg/build/standards/chunking_standards.md#35-sources-that-are-short-or-only-refer-elsewhere)
for how default retrieval handles reference-only text and how to query it
explicitly. This is a single-query check. Use the selected working group's CQs
for a full work-scope retrieval evaluation.

| Smoke result | Location |
|---|---|
| Overall result, time, exit code by step, and log SHA | `logs/common/bootstrap/smoke-<UTC-timestamp>/result.json` |
| Original files, parsed output, JSON-LD, and chunks | `source/data/`, `source/ontology/`, and `source/vectordb/` within the same run directory |
| Verification Neo4j user and password | `source/.env` in that run directory (`NEO4J_USER` and `NEO4J_PASSWORD`) |
| Per-step diagnostics | `<stage>.log` in the same run directory |
| Sample CR search cache, input hashes, and generation record | `source/logs/common/bootstrap/formal/cr-search/` in the same run directory |
| Graph and vector databases | Docker containers and named persistent volumes first created for this verification run |

**Verification database credentials.** Smoke generates a fresh password for
each run, saves it in `<run-directory>/source/.env`, and uses that password to
start Neo4j. `NEO4J_URI` in that file contains this run's RAN1 address. The
account is `neo4j`. The `.env` in the installed distribution root is a different
file. Its password may fail against the verification database. Use the run's
`source/.env` for manual access as well. Do not paste passwords into chat or
logs, or overwrite one `.env` with the other.

**Once the smoke test passes**, send [one question](internal_user_manual.md#first-question)
in the current session. The agent checks for `status: PASS` in this run's `result.json` and
looks up the available evidence. See `next_action` for [how to start with one question and
select additional sources](internal_agent_workflow.md#after-smoke). The following steps are
for the agent or for manual use.

**Continue to a practice task.** Run question and capability commands inside
`source_only_work_root` in `result.json`. That directory has the verification
database's `.env` and actual smoke scope settings. From the installed
distribution root, run the following. Find `source_only_work_root` in the
last JSON printed by the installer and fill in the absolute path to
`result.json` in its parent directory.

```bash
(
set -euo pipefail
SPECTRA_RELEASE_ROOT="$PWD"
PY="$SPECTRA_RELEASE_ROOT/scripts/common/bootstrap/.venv-cpu/bin/python" # GPU profile uses scripts/common/bootstrap/.venv/bin/python
SMOKE_RESULT='' # Absolute path to result.json, next to the source_only_work_root directory
: "${SMOKE_RESULT:?Specify the result file from this run}"
SMOKE_COMMAND=(-c '"$PY" -B scripts/common/bootstrap/prepare_agent_task.py --help')
SMOKE_WORK_ROOT="$("$PY" -B - "$SMOKE_RESULT" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text())
if data.get('status') != 'PASS':
    raise SystemExit('Confirm that the smoke test passed before the first-use exercise')
root = Path(data['source_only_work_root'])
if not root.is_absolute() or not root.is_dir():
    raise SystemExit('Check the absolute path to the smoke work directory')
print(root)
PY
)"
cd "$SMOKE_WORK_ROOT"
env -u NEO4J_USER -u NEO4J_PASSWORD \
  -u NEO4J_URI -u NEO4J_BOLT -u NEO4J_PORT_BASE \
  -u QDRANT_URL -u SPECTRA_EMBEDDING_CONFIG PY="$PY" bash --noprofile --norc "${SMOKE_COMMAND[@]}"
)
```

This example checks the result file, `PASS`, and the work directory before
printing the task-pack command's help from that directory. It uses the work
directory's database and embedding settings and inherits the install virtual
environment's absolute Python path `PY` and company CA and proxy settings.

- When using a one-shot agent terminal tool, put the actual task command after
  `-c` and execute the block in the same tool call. Start from the distribution
  root each time.
- To enter several commands in a user terminal, change it to `SMOKE_COMMAND=()`
  to open a subshell. Run the user manual's commands there, then use `exit`
  to leave the practice shell.

**Clean up verification resources.** Keep originals, logs, the work source
directory, and databases until you finish validating and using the results.
For decommissioning a verification environment, retain the result, input SHAs,
and any minimum necessary records. Clean up only **that run's directory and
containers and volumes you created**. Preserve shared images and other
databases. In `result.json`, find `namespace.daemon_id` and the container IDs and
attached volumes under `created_services`. Compare them with the current Docker environment.
Verified container IDs stay in the record even if a later stage fails. Use the mount list to
identify attached volumes and verify their ownership separately before deletion. Volumes created
before container startup may be absent from the record. Leave any unconfirmed resource in place
for the operator to inspect.
For another smoke run, use a new machine or isolated Docker namespace, or have
the operator explicitly clean up only the databases
owned by the old verification run before starting in a fresh run directory.
Automatic deletion or resume is not available. For more work data, choose
the scope in the next section and build in a separate, empty database
environment. For meetings, continue to
[select TDoc contents](#bounded-tdocs) or
[select decisions in final meeting reports](#bounded-reports). Keep the three
selected arrays unchanged between preparation in §6 and execution in §7.
To add a later meeting to a completed TDoc setup, use the
[bounded TDoc append procedure](internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build).


### 5.2 Select the data for your work

**Choose the working groups (WGs) and the download scope separately.** Start with one question or
deliverable, the data types it needs, the spec numbers and exact releases or meeting folders and
dates, and the available allocation and budget for RAM, disk growth, and time. Check whether your
existing data is sufficient. If you need more, start with one of the supported small work builds
below. On a personal PC, start small and run jobs one at a time. On a server, have the operator
confirm the allocation, existing services, and isolated environment. For the questions to ask and
how to choose a route, see the [getting started guide](internal_agent_workflow.md#installation-target).

After testing the links between processing paths with the fixed `--smoke` inputs, select work data
by type. For RAN1–5, choose **TS/TR by spec and release**, **TDocs and final meeting reports by meeting
range or exact folder**, **CRs by official pack URL and release**, and **email by exact message ID**.
TS and TR can be selected together in one run. TDocs, meeting reports, CRs, and email are separate
builds, each with a fresh source checkout and empty DB environment. Each route uses the regular
parsers and loaders and checks item identity, text, knowledge graph (KG), and vectors against the
selected scope. These checks cover a different scope than the authored competency questions (CQs)
for a whole WG. Use the `full` route only after reviewing the data and resource requirements and
explicitly choosing a full WG build.

**Changing scope.** Compare options with `--preview` before starting a build. Once the runner
records its context or steps in `state.json`, even a preview of another scope is refused.
Use a fresh checkout for the new scope and keep the original `scope.json` and `state.json` for resuming.

<a id="bounded-examples"></a>

#### Examples by goal and shared setup

Choose **one** example that matches your goal. The specs, meetings, and messages in this table
illustrate the selection syntax. Substitute the data you need. The official listing and download
steps check availability. To check the pipeline connections first, use the fixed inputs in §5.1.

| First task | Example starting scope | Example command |
|---|---|---|
| Answer a question about a specification | One specification, TS 38.214 Release 18 | [Select TS or TR](#bounded-specs) |
| Analyze a technical report | One report, TR 38.743 Release 19 | [Select TS or TR](#bounded-specs) |
| Analyze meeting contributions | One RAN1 folder, `TSGR1_121` | [Select TDocs](#bounded-tdocs). One meeting can still have thousands of contributions |
| Check meeting decisions | The final report for RAN1 `TSGR1_115` | [Select a meeting report](#bounded-reports). Builds listing metadata and decisions |
| Analyze change request text | One official CR pack for a given WG and release | [Select a CR pack](#bounded-cr). Check how many documents it contains |
| Analyze email | One exact message ID | [Select email](#bounded-email). Select further context in the next scope |

**Where to run the commands.** In Bash on Ubuntu or Linux, go to the repository root of your work
checkout. Confirm the path with `pwd` and check that `test -f scripts/common/bootstrap/install.sh`
returns exit code 0. If you open a new terminal, set the shared arrays again.

```bash
PROFILE_ARGS=(--profile cpu) # use --profile gpu on the GPU path
RESOURCE_ARGS=(--target pc --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5)
```

The arrays above are for a personal PC. **On a server**, change `--target pc` to `--target server`
in `RESOURCE_ARGS`, set the profile in `PROFILE_ARGS`, and specify the [required limits](#installation-target).
These values are examples. They reserve 5 GB of free disk and 2.5 GB of available memory, and set a
stop threshold of 20 GB in disk growth. They do not guarantee the total space needed or cap RAM use.
Use values that reflect the available allocation and the user's budget. See [run limits](#resource-limits).
Choose one `SCOPE_ARGS` below and reuse all three arrays for preview, setup in §6, and execution in §7.

<a id="preview-results"></a>

#### Read the preview before continuing

**Run `echo "$?"` as the very next command**, or check the exit code reported by your agent's execution
tool. Read the short preview JSON and verify these fields.

| What to check | Expected result and next action |
|---|---|
| Exit code and execution scope | Confirm exit code `0`, `execute: false`, `writes: 0`, and `network: 0` |
| Target and profile | `target` matches `pc` or `server` (`null` if omitted). `profile` matches the selected `cpu` or `gpu`. |
| Bounded work build | `selection.mode` is `bounded`, and data, specs, and releases in `selection.selection` match the request |
| Meetings and counts | Compare `selection.meetings.<WG>.folders` with `selection.counts`. One spec gives `spec_release_pairs: 1`; one email gives `email_messages: 1` |
| Fixed smoke test | Confirm `selection.mode: smoke`. This path is separate from spec and meeting selection for work |
| Resources | Check `disk`, `memory_reserve_state`, `maximum_growth`, and `next`. If the exit code is nonzero or a resource check blocks the run, address the cause and repeat the preview |

Unmeasured numbers in `estimate` are `null`. If you set `--max-new-gb` and there is no baseline
yet for measuring growth, `maximum_growth.state` is `unknown`. Check the space needed for the
build separately even when the exit code is 0. After confirming the scope
and limits, replace `--preview` with `--plan`, leaving the other options in place. For input
errors, follow the relevant row in §10. Keep required options and do not switch to `full` just
to get past an error.

<a id="bounded-tdocs"></a>

#### Start a small work build with meeting TDocs

Before copying these commands, set `PROFILE_ARGS` and `RESOURCE_ARGS` from [shared setup](#bounded-examples)
in the same Bash session.

To search or analyze contributions from one or two meetings, use `--data-kind tdoc`.
**The smallest unit for a work TDoc build is one meeting folder.** The build downloads every
contribution on the official collection list for that folder. One meeting can have thousands of
items, unlike the one-TDoc smoke check. Apply company, agenda, and topic filters at query time.
If you only need decisions, consider the `--data-kind meetings` route below. This example selects
the folder for RAN1 meeting #121.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --data-kind tdoc --min-company-tdocs 1
  --meeting RAN1:TSGR1_121)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

Select a range with an argument such as `--scope RAN1:120-121`. Both endpoints are included, along
with bis and electronic meetings with those numbers. In the current catalog this includes
`TSGR1_120`, `TSGR1_120b`, and `TSGR1_121`.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1:120-121 --data-kind tdoc --min-company-tdocs 1)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

To choose only the two regular meeting folders:

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --data-kind tdoc --min-company-tdocs 1
  --meeting RAN1:TSGR1_120 --meeting RAN1:TSGR1_121)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

RAN2–5 use the same syntax. Check the [meeting catalog in your checkout](#meeting-folders) and use
`--exclude-meeting WG:folder` where needed. **A WG without both range endpoints or an explicit
meeting selection is not enough to start a bounded TDoc build.** Check the selected folders in
preview, then reuse the arrays for `--plan` in §6 and execution in §7. Distinguish folder count
from actual file count and size, and set the disk and memory limits described below.

Regular and bis meetings are distinct. If two folders refer to the same canonical meeting, such
as `TSGR1_100` and `TSGR1_100_e`, preview reports both names and stops. Use `--meeting` to select
the one you want. If the selection includes a folder outside the intended scope, such as a canceled
meeting, exclude it with `--exclude-meeting` and check the revised list.

For your first TDoc build on either a PC or a server, use this plan command in place of the general one in §6.
Review the plan, then run the next installation command it prints. That command prepares the pinned
model, checks the environment, and stops after listing the meeting files, before downloading TDocs.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" \
  "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --until bounded.meetings.urls --plan
```

If list generation stops early, retain `--until bounded.meetings.urls` as in the
[retry example in §8](#retry-work-build). Once the list is ready, review the count and resource
limits. When ready to fetch originals, remove `--until bounded.meetings.urls` from the printed
execution command and keep the same profile, scope, and limits. It downloads one file at a time. To narrow the
scope again, stop and plan in a fresh work checkout. Leave the started run's `scope.json` and
`state.json` unchanged.

This route downloads the selected TDoc lists and documents, builds the Phase 1 meeting and
contribution graph and the Phase 6 text and vectors, and checks correspondence among the source,
KG, and vector DB (VDB). It checks every stored vector's dimensions, distance configuration,
finite values, and unit length. It also re-encodes one representative chunk per TDoc with the
same encoder for comparison. Vectors are read in batches of up to 256, and re-encoding takes
longer as document count grows. This verifies that text and stored vectors match. For search
relevance, test actual questions against known correct evidence. The whole WG's TS, TR, CRs,
mail, and meeting decision graph are separate data. References to other meetings or specs do not
expand the scope. Plan additional data if your work requires those originals. Set the minimum
contribution count for company nodes at initial preparation, for example `--min-company-tdocs 1`,
and keep it for the build.

Start with fresh source and an empty DB. To add meetings after completion, follow the
[bounded TDoc append procedure](internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build)
and leave the original `scope.json` and `state.json` in place.

<a id="bounded-specs"></a>

#### Start a small work build with specific specs and releases

Choose a **bounded build** for question answering on TS/TR from RAN1–5. Unlike `--smoke` with
its fixed inputs, you choose the WG, kind, spec number, and release. You can mix TS and TR from
different WGs and choose **one release per WG, kind, and spec combination**. Different specs
in the same WG can use different releases.

**One TS.** Use this syntax to select specs of the same kind and release. Keep the part after
the decimal point, such as `38.214`. `38` is not a valid spec number for this option.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --data-kind TS --spec RAN1:38.214 --release 18)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

Adding `--spec RAN1:38.211` applies the chosen release to that spec too.
**One TR.** Use `--data-kind TR` and the TR number for its WG.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN3 --data-kind TR --spec RAN3:38.743 --release 19)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

To choose different releases per spec or mix TS and TR, repeat `--document`. Its format is
**`WG:kind:spec:Release`**. Name every selected WG with `--scope` too.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --scope RAN3
  --document RAN1:TS:38.211:18
  --document RAN1:TS:38.214:19
  --document RAN3:TR:38.743:19)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

This example selects two RAN1 TS documents at Releases 18 and 19 respectively and one RAN3 TR
while preserving the three exact combinations. Omit `--data-kind` to infer TS and TR, or explicitly
provide the matching list. Do not combine `--document` with `--spec` or `--release` or request two
releases for the same WG, kind, and spec. A meeting or folder does not select TS/TR data. Use the
separate path above for meeting TDocs.

Keep the same options from preview through `--plan` in §6 and execution in §7. The installer saves
`--document` and `--spec` as distinct scopes even for the same specification and release. The official archive lookup and download confirm availability. Within the release, the
build chooses the newest version in the official list and records the SHA of the original and
extracted text. It collects only the selected sources and verifies parsing, reference hubs, SHACL,
KG, VDB, source links, and search within scope. This is distinct from completing the whole WG's
original CQs. The vector check covers dimensions, Cosine distance configuration, finite values,
and unit length for every stored point. It re-encodes one text sample per spec and release with the
same encoder for comparison, recording model revision, input SHA, and cosine similarity. This
verifies encoding and storage consistency. Test relevance separately with actual questions and
known correct evidence. The TR route builds the document KG, including the title and release,
and text VDB from the verified original. Chunks include section text, table cells, table and figure
captions, and linearized equations as supported by the WG parser. Use the original images and
equations for figure contents and exact mathematical notation. For impact, WorkItem, and decisions,
follow the full build's separate evidence and approval workflow. To run conversion, KG, and VDB
separately, choose a data-specific `--until` stage in the [partial execution guide](#distinguish-partial-execution-from-inspecting-a-plan).

Use a fresh source folder and empty DB. In `scope.json`, `namespace` distinguishes files and run
records by selection. It does not isolate ports or collections. Do not start a separate build on
the same daemon as an existing DB for a selected WG. Multiple WGs use separate Neo4j instances
and one shared Qdrant. Heavy loading and embedding run sequentially. A bounded TS/TR build keeps
its initial SHA contract and preflight rejects even `--task` or `--dry-run` in the regular Phase
10/11 scripts. Query existing versions or build more specs or releases with fresh source and data
and an independent DB. Follow the [update guide](internal_update_guide.md) for Phase 10/11 updates
to a full build.

#### Build final meeting reports, CRs, and email separately

Choose one of these three examples for `SCOPE_ARGS`. Run its `--preview`, then `--plan` in §6,
then the build in §7. Use fresh source and an empty DB when changing types. These examples do not
collect all TDoc, TS, TR, and mail for a WG.

| Data | Required input | What the build produces and checks |
|---|---|---|
| Final meeting report | `--data-kind meetings` plus a meeting range or exact folders | Document, meeting, and agenda metadata from the official TDoc list, plus decisions and decision-text vectors from final reports. It does not download every contribution |
| CR | `--cr-pack WG:Release:official_ZIP_URL` | Actual CR covers, text, and document vectors for the chosen WG and release. Check TS section changes, WorkItems, and final decisions in a full build with those inputs |
| Email | `--mail-message WG:archive_code:msg_id` | Original message, thread metadata, sender, and text vectors. Starts with an independent mail graph without TDoc links. This is distinct from checking the full thread or cross-document links |

<a id="bounded-reports"></a>

Before copying these commands, set `PROFILE_ARGS` and `RESOURCE_ARGS` from [shared setup](#bounded-examples)
in the same Bash session.

**Final meeting report.** Check the actual folder in preview. This example selects one
meeting. A range such as `--scope RAN1:120-121` also works.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1 --data-kind meetings
  --meeting RAN1:TSGR1_115)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

This route downloads the official list and originals identified as final or approved reports.
If the name and list do not identify a report, it stops for that meeting. It does not download
random contribution ZIPs as substitutes.

<a id="bounded-cr"></a>

**CR.** Copy the official TSG_RAN meeting's `Docs/RP-number.zip` URL and specify the WG and
release to process. Confirm the pack's WG, release, and the CRs you need first.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1
  --cr-pack RAN1:18:https://www.3gpp.org/ftp/tsg_ran/TSG_RAN/TSGR_102/Docs/RP-233707.zip)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

Repeat `--cr-pack` for more than one pack. The actual covers must include CRs for the chosen WG
and release. Parsing stops if none match. A bounded build allows 64 MiB of source files, 256 MiB
in unpacked files, and 10,000 entries per WG. Adjust the scope if the pack is too large or the
archive format unsupported.

<a id="bounded-email"></a>

**Email.** Look up `archive_code` and `msg_id` in the message's A2 link on the official ETSI archive.
For example, A2 value `3GPP_TSG_RAN_WG1;88b80529.2311C` becomes `RAN1:2311C:88b80529.2311C`.

```bash
SCOPE_ARGS=(--build-mode bounded --scope RAN1
  --mail-message RAN1:2311C:88b80529.2311C)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

Repeat `--mail-message` up to 32 times. Limits are 2 MiB of detail HTML and 8 MiB of body data
per message and 32 MiB of response data per WG. This pins message IDs rather than selecting
date ranges or entire archives. Read available thread context in the selected messages. If
you need more, build a new scope that includes the additional exact IDs. This route retrieves
bodies and metadata. When needed, follow official source links to get attachments separately.

To add CRs, meeting reports, or email, build with fresh source and data and an independent DB
environment. See the [update guide](internal_update_guide.md) for adding meetings to a bounded
TDoc build and Phase 10/11 updates to a full build.

<a id="resource-limits"></a>

#### Pre-install inspection and run limits

`--preview` uses only the Python standard library. It installs nothing, writes no files,
and makes no network calls. It displays the selection and the resources it can currently
inspect. `--plan` is the separate command that sets up the environment and shows the stage plan.
Preview counts WGs, meeting folders, and spec–release combinations from the local catalog and
inputs. The `estimate` fields for remote files (`source_file_count`), download bytes
(`source_download_bytes`), peak disk usage (`total_peak_bytes`), peak memory use (`peak_memory_bytes`),
and run time (`processing_seconds`)
are `null` because preview does not measure them.

In shared setup, `--min-free-gb` is the free disk to reserve on each inspected filesystem,
`--max-new-gb` is the sum of disk used across the inspected filesystems since the start of
the run, and `--min-memory-gb` is the available-memory stop threshold. GB means one billion
bytes. **Keep passing the same options** through setup and execution. Limits do not predict
required capacity. Growth also includes space other programs use on the same filesystem.
By default the installer checks for 2 GiB of available memory. It checks before starting and
about once a second while running, and stops the child work it started if it observes a
shortfall. This is neither a measured minimum RAM requirement for the entire installation nor
an operating-system cap on instantaneous growth. For a hard RAM cap, the user or operator sets
limits in WSL or the container environment. Use the time budget to plan data selection and
expansion. The installer does not enforce a time limit. Account separately for base packages,
models, images, and databases and for growth from selected data. Use actual measurements from
the first run to choose the next scope. The CPU profile uses two compute threads unless
overridden. On a personal PC without explicit limits, use `RESOURCE_ARGS=(--target pc)`.
On a server, specify the [required limits](#installation-target). For a full build, set limits
appropriate to the selection.

The installer checks the repository, virtual environment, pip and Hugging Face caches,
temporary storage, and any Docker storage it can inspect. Check inaccessible daemon storage
or memory outside WSL separately. Resource baselines are saved in
`logs/common/bootstrap/resource-budget-<profile>-<smoke|work>.json` and retained on resume.
Changing cache locations or limits is a change to the contract for the current run, so the
installer refuses to continue. If setup discovers Docker storage on another filesystem, it
adds a baseline for that filesystem without changing the earlier ones. Subsequent stages and
resumes calculate growth against all saved baselines. If resources run low, the installer
stops current work and preserves verified download ranges and stage outputs. Inspect partial
work build outputs and status, then resume as described in [§8](#retry-work-build). Preserve
baseline and state files. External services and other processes are not stopped automatically.

For a work build after smoke, go to **the root of a fresh source checkout set aside for work**.
If you opened a sandbox subshell for practice, leave it with `exit` first. Choose folders from
the local meeting catalog and check them with `--preview` before installation. Use `--plan` in
§6 to save your scope. Review the additional download size, prerequisites, and resource limits
before starting the build.

#### Supported routes and prerequisites

The examples below are Bash arrays. Choose **one**. The table includes prerequisites for company
normalization and CQs.

| Goal | Supported route and requirements |
|---|---|
| Bounded build for RAN1–5 TS/TR | Set `--build-mode bounded` and each WG, kind, spec, and release. Use `--document` for per-document releases or mixed TS/TR, with the dedicated route and scope-specific checks |
| Bounded build for RAN1–5 meeting TDocs | Set `--build-mode bounded --data-kind tdoc` and a closed meeting-number range or exact folders. Uses Phase 1 and 6 and selection checks for those meetings |
| Full RAN1 work build in an empty DB | Use `--build-mode full --scope RAN1` or specify a meeting range within the baseline catalog. The selection must include every meeting the authored CQs require, or execution stops |
| Full RAN2–5 work build in an empty DB | Name the WG, for example `--build-mode full --scope RAN2`. Builds independently with each WG's own company aliases |
| Bounded build for RAN1–5 final meeting reports | Use `--build-mode bounded --data-kind meetings` with a meeting range or folder. Uses the regular Phase 1 metadata and Phase 2 decisions with selection checks |
| Bounded build for RAN1–5 CRs | Use `--build-mode bounded --cr-pack WG:Release:official_ZIP_URL`. Distinguish CR document and text checks from TS section relationship checks |
| Bounded build for RAN1–5 email | Use `--build-mode bounded --mail-message WG:archive_code:msg_id`. Builds an independent mail KG and text VDB for the exact message |
| First connection check across data types | The fixed inputs in §5.1. Separate from the routes for selecting work data |
| First full build with a meeting-number range | `full` supports selecting meetings and derived TDoc data. The selected WGs' other data and CQ prerequisites still apply |
| Add or update one meeting in a full work DB | [Phase 10 in the update guide](internal_update_guide.md#2-update-meeting-materials). This is separate from editing saved bootstrap scope |
| Add a meeting to a bounded TDoc DB | Use the separate append-scope record in the [update guide](internal_update_guide.md). Preserves the initial bootstrap contract |

Feature loading connects assertions only when the actual relationship endpoints for the selected
WG and the original SHA and citation have been verified. The run record distinguishes out-of-scope
assertions from those lacking evidence. Loading RAN2 Capability data requires TS 38.306 and
`ran2_ts_sections`. Selecting only other WGs does not open these RAN2 inputs. Verify the entire
manifest in an environment with all reviewed originals. For links between sources and assertions,
see the [ontology guide](internal_ontology_guide.md). For build completion, see the
[acceptance criteria](internal_deployment_readiness.md#%EC%B5%9C%EC%8B%A0-%EC%9E%91%EC%97%85-%EC%86%8C%EC%8A%A4%EC%9D%98-%EC%B5%9C%EC%A2%85-%EC%9D%B8%EC%88%98-%EC%A1%B0%EA%B1%B4).

#### If you choose a full WG build

Only when you select **all WGs and all meetings without filters** (`full: true` in `scope.json`)
does `doctor.py` check free disk space against the previous development environment's
**disk usage of about 539 GB**. The repository used about 469 GB (319 GB for originals and
extracted files, 136 GB for parsed output, and 14 GB for ontology input). Docker volumes used
about 70 GB (62 GB for Qdrant and 8 GB for Neo4j). The check adds these amounts on a shared
filesystem and checks them separately on distinct filesystems. Peak disk usage, minimum RAM,
and CPU processing time for a new build require separate measurements.

These examples collect large amounts of data. Specify `--build-mode full` explicitly rather than
using `--scope RAN1` by itself to start a new full build. Meeting filters do not narrow TS, TR,
CR, or mail. Choose WGs and meetings that satisfy dependencies and authored CQ requirements.

```bash
# All RAN1 meetings and RAN1 TS, TR, CR, and email
SCOPE_ARGS=(--build-mode full --scope RAN1)
```

```bash
# RAN1 meetings 100–123 and RAN1 TS, TR, CR, and email
SCOPE_ARGS=(--build-mode full --scope RAN1:100-123)
```

This range selects 39 meeting folders from the current baseline catalog and passes the preflight
for required meeting numbers in the original RAN1 CQs. The following installation steps verify
downloads, CQ execution, and KG and VDB construction separately.

```bash
# All RAN1 and RAN2 meetings and each group’s data
SCOPE_ARGS=(--build-mode full --scope RAN1 --scope RAN2)
```

```bash
# All RAN1–5 and TSG_RAN data in the current stage list
SCOPE_ARGS=(--build-mode full --scope RAN1 --scope RAN2 --scope RAN3 --scope RAN4 --scope RAN5 --scope TSG_RAN)
```

Omit scope arguments to reuse a saved selection. On resume, preserve the saved contract and
do not add new `--scope` or `--build-mode` arguments. When setting up a full build for the first
time or changing a scope that has not started, explicitly supply `--build-mode full` and the
WGs as shown above.

Each build covers the data built on that PC. Cross-WG questions require graphs and collections
for all the WGs they need. You can select each RAN WG independently. If an existing RAN1 company
alias file is available, other WGs use it as a normalization reference and record its SHA.
`TSG_RAN` impact calculation needs the TS section collections for all five WGs, so select
RAN1–5 as well.

By default, company nodes and contribution relationships are created for companies with at
least 10 contributions in the selected data. You can adjust the threshold before the first
build to test company relationships with a small set of originals.

```bash
SCOPE_ARGS=(--build-mode full --scope RAN2 --min-company-tdocs 1)
```

This changes the minimum TDoc count per company, not the selected meetings, specs, or mail.
Saved in `scope.json`, the threshold applies to company creation and expected-identity checks.
It is fixed once the build starts. To compare another threshold, use a separate environment.

| Notation | Meeting selection |
|---|---|
| `RAN1` | All of RAN1 |
| `RAN1:110-120` | 110 through 120, including bis folders with those numbers |
| `RAN1:110-` / `RAN1:-99` | Open-ended range at either end |
| `RAN1:115` | 115 and any listed bis folders with the same number |
| `TSG_RAN` | All plenaries, with no number filter |

<a id="meeting-folders"></a>

#### Select exact regular, bis, and electronic meeting folders

Use `--scope` once per WG. `RAN1:115` includes 115 and listed bis folders with the same number.
To distinguish regular, bis, and electronic meetings or to pick nonconsecutive meetings, check
the exact names in the local catalog before installing. For other WGs, replace `ran1` in the
filename with `ran2` through `ran5`.

```bash
cat scripts/common/bootstrap/seeds/meeting_list_ran1.txt
```

Distinguish the official folder name, the meeting ID that preserves the original notation,
and the normalized meeting ID. For COVID-era electronic meetings (`e` or `Electronic`) and
RAN5 folders with place names or doubled underscores, use the actual folder name. Full-text
search may use the preserved ID, while the KG's `canonicalMeetingNumber` and update workflows
can use the normalized ID. Confirm which field your filter compares.

| Official meeting folder | ID preserving the original notation | Normalized ID |
|---|---|---|
| `TSGR1_100_e` | `RAN1#100-e` | `RAN1#100` |
| `TSGR1_104b-e` | `RAN1#104b-e` | `RAN1#104b` |
| `TSGR4_94_eBis` | `RAN4#94bis-e` | `RAN4#94bis` |
| `TSGR5_86_Electronic` | `RAN5#86-e` | `RAN5#86` |
| `TSGR5__107_Malta` | `RAN5#107` | `RAN5#107` |

Keep `b` and `bis` variants distinct from the regular meeting with the same number. Use the
spelling in the catalog. For existing full builds, preserve the data in each folder when
multiple folders share a normalized ID. Apply normalization
when comparing originals, parse results, KG, and VDB. A bounded TDoc build or append rejects
multiple folders sharing a normalized ID. Choose the one you need with `--meeting` or
`--exclude-meeting`. For implementation details and more examples, see the
[meeting ID normalization rules](../../tsg/build/standards/meeting_id_normalization.md#3-normalization-rules).

| Option | Selection |
|---|---|
| `--meeting WG:folder` | Include only the named folder. Repeat for the same WG to select several folders |
| `--exclude-meeting WG:folder` | Exclude that folder. Repeat as needed |

Folder conditions apply within the WG and number range set by `--scope`. Unlisted names,
out-of-range conditions, or including and excluding the same folder are input errors.
This example previews only regular meetings RAN1 #114 and #116. It is **a partial collection
and parsing scope**. The later preflight separately checks which meetings a full build needs
for the authored CQs.

```bash
SCOPE_ARGS=(--build-mode full --scope RAN1 --meeting RAN1:TSGR1_114 --meeting RAN1:TSGR1_116)
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --preview
```

After running `--plan` in your work checkout and setting `PY` for your profile in §6, use
these read-only commands to list all RAN1 folders and then the folders in your saved scope.

```bash
"$PY" -B scripts/common/bootstrap/prepare_scope.py --list-meetings RAN1
"$PY" -B scripts/common/bootstrap/prepare_scope.py --show --details
```

Pass the same `SCOPE_ARGS` with the include and exclude conditions to the installer. Omitting
all scope arguments reuses the folder conditions too. To change the full scope before starting,
supply `--build-mode full`, the new `--scope`, and necessary folder conditions, and check the
plan again. Once the build starts, the folder conditions are fixed.

<a id="회의-범위가-적용되는-원천"></a>

#### Which data the meeting range filters in a full build

These rules apply to `--build-mode full`. For [bounded TDoc builds](#start-a-small-work-build-with-meeting-tdocs),
see the dedicated procedure above.

Meeting ranges in the full path select from the tracked collection catalog. The current
catalog covers RAN1 84–123, RAN2 93–132, RAN3 91–130, RAN4 78–117, and RAN5 76–110. This
is the baseline the distribution uses. It does not automatically include the latest remote
meetings. An endpoint outside the catalog produces a warning and selects only listed meetings.
Use `--show --details` after setup in §6 to inspect the actual selection.

| Data and outputs | Meeting range behavior |
|---|---|
| Meeting documents, TDoc lists, and their TDoc KG, decision KG, and TDoc VDB | Processes input prepared from the selected meetings |
| TS, TR, CR, mail, and their derived KG and VDB | Processes all data of those kinds for the chosen WGs, regardless of meeting range |

**Download only the originals for selected specs and releases.** The standalone TS/TR collectors
provide `--specs`, `--min-release`, `--max-release`, and `--releases`. For commands and per-selection
records, see the [specification download guide](../../tsg/build/phase-0/step_3_specs_download.md).
These options apply to collection. They are distinct from `--scope` and do not automatically
limit the full bootstrap's KG and VDB to those sources. To narrow your own build further, consider
the generation, loading, and CQ input contracts together and verify them using the
[agent workflow guide](internal_agent_workflow.md).

The scope assumes **a fresh curated source tree and an empty data area**. Decompression, some
parsers, and vector generation enumerate every file in their input directories. If you copy
sources and parsed files from a different scope first, `--scope` alone does not filter them out.

#### Check meetings required by the authored CQs

**A full work build must include meetings needed by the authored CQs.** Each meeting referenced
by a question's Meeting or AgendaItem must be selected. The check compares references in
`meetingNumber` and the Meeting's `canonicalMeetingNumber`. A full run with `RAN1:100-120`
is rejected because Phase 1, 2, and 4 questions require #121. `--plan` reports the missing
meeting, and actual installation checks the prepared scope before fetching the model or original
documents. Scope inclusion is a prerequisite. The original gates separately verify source
documents, exact meeting identifiers, and CQ results.

This example **checks that the missing meeting blocks the full run**. Start at the repository
root with the CA and proxy settings described above. Set `PROFILE_ARGS` and `RESOURCE_ARGS`
from [shared setup](#bounded-examples). Setup creates the virtual environment, packages, `.env`,
and the selection list. The subshell leaves your shell variables unchanged. The example scope
saved by `--plan` remains in `scope.json`. No collection, KG, or VDB work starts.

```bash
(
  case "${PROFILE_ARGS[*]}" in
    '--profile cpu') PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python" ;;
    '--profile gpu') PY="$PWD/scripts/common/bootstrap/.venv/bin/python" ;;
    *) printf '%s\n' 'Set PROFILE_ARGS from section 5.2 first.' >&2; exit 2 ;;
  esac
  SCOPE_ARGS=(--build-mode full --scope RAN1:100-120)
  PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --plan || exit 1
  "$PY" -B scripts/common/bootstrap/prepare_scope.py --show || exit 1
  "$PY" -B scripts/common/bootstrap/run_bootstrap.py --check-scope
)
```

The last command is expected to report missing meeting #121 and exit with code 2.
`--check-scope` checks the meeting scope for authored CQs. It does not judge download, loading,
or CQ execution results. For the actual build, choose updated `SCOPE_ARGS` that include the
required meetings, run the plan in §6, and verify the scope. To test only some stages, use
`--until` in §8 and record the result as a partial run.

To start over with a different scope, prepare a fresh source folder and either **a new PC or
an independent DB namespace**. The scope is fixed after build stages begin. Do not change it
by deleting state JSON or reusing existing volumes.


### 5.3 Inputs that require reading the original documents

Distinguish automatically collected data from inputs that require a person to read the source
and make a judgment. From originals downloaded on your PC, prepare review inputs for confirmed
Feature composition, precise Procedure types, and E5 email questions. Record each judgment with
its evidence. See the [ontology guide](internal_ontology_guide.md#prepare-review-inputs-from-your-own-sources)
for blank `.example.json` templates and the local review input locations.

After preparing the review inputs, check the relevant loading and CQ results.
`awaiting_local_review` means those inputs are still missing. To include E5 in a full bootstrap,
collect and normalize mail through E0 as described below, prepare the review inputs with your
agent, and then start the build. The smoke test in §5.1 checks components with one email
message. Prepare work E5 review inputs separately using this procedure.

#### Prepare a first build that includes E5

First prepare the installation virtual environment and scope with `--plan` in §6. Before the
first actual build in §7, fix the RAN1 E0 originals, normalized data, and review inputs.
The E5 direct-channel questions currently run for RAN1. These are prerequisites **when you choose
to collect RAN1 mail for work**. Smoke downloads only its designated message, which is separate
from agreeing to full mail collection. Mail collection starts from the beginning of the WG's NR
archive and is not narrowed by the meeting range.

```bash
: "${PY:?Select the virtual environment Python from section 6 first}"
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

Continue only after each command succeeds. For a collection failure, follow the retry procedure
for the same data. Next create the actual JSON as described in
[review inputs from local originals](internal_ontology_guide.md#prepare-review-inputs-from-your-own-sources)
and check it with `--question-digest` and `--check-review`. Do this preparation directly
with the E0 tools before bootstrap execution creates `logs/common/bootstrap/state.json`.
If a partial `--execute` fixes the bootstrap state first, adding E5 review inputs later
changes the run's identity and resume refuses. If state already exists, follow §8 for recovery
instead of deleting or editing it.

The full run in §7 reuses downloads on the same PC and checks them through the regular
collection, normalization, and CQ stages. Preparing and fixing the review inputs completes
original-source review. Check actual E5 vector measurements and CQ results in the relevant
stages of the full run.

## 6. Prepare the selected build and check its plan

**Before you start.** From the repository root, set up the CA and proxy as described above
and set `PROFILE_ARGS`, `SCOPE_ARGS`, and `RESOURCE_ARGS` from §5.2 in the same Bash session.
Keep the values you checked in preview. For your first TDoc build, use the [plan that stops at the
file list](#bounded-tdocs). For other builds, use the command below.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --plan
```

**What this command does.** `--plan` sets up the installation. It installs the virtual environment
and packages and saves `.env`, initial lists, and scope. It does not download model weights or
3GPP or email data or build databases. It performs basic network checks and is distinct from
an offline inspection.

If the proxy triggers `range_status_200` while fetching packages, use the
[full-download examples without Range requests](#wheel-full-download). They show complete
commands for one TS and one meeting's TDocs, how to preserve your selection, and what to check
afterward.

| Output section | What it does and what to expect |
|---|---|
| `1. 파이썬` (Python) | Checks the selected Python version and CPU or GPU profile compatibility |
| `2. 가상환경과 패키지` (Virtual environment and packages) | Creates or checks `scripts/common/bootstrap/.venv-cpu` for CPU or `scripts/common/bootstrap/.venv` for GPU. Installs pinned pip and packages and runs `pip check`. Interrupted transfers can resume automatically or use a verified wheelhouse |
| `3. .env` | Creates a file with mode 0600 from the template. Generates a random Neo4j password only when the existing value is empty and does not print it |
| `4. 범위` (Scope) | Prints the number of prepared baseline inputs (`초기 입력 N개를 준비했다`) and selected WGs. Reuses identical files |
| `5. 점검` (Checks) | Counts `OK · WARN · FAIL`. If the model is not cached, it tells you it will be downloaded during the build. Model connection failures and mismatched existing files are separate checks |
| `6. 계획(구축 작업 미실행)` (Plan, no build work executed) | Shows real stage IDs such as `p0…@RAN1`, remaining stages, inputs, environment variables, open prerequisites, or missing CQ meetings |

The plan stops if package installation or scope preparation fails. For a work scope,
keep `NEO4J_PASSWORD` from **the repository-root `.env` of the work checkout** secure.
If you supply an initial password for a new DB, avoid a leading `-`. Neo4j reads it as an option.
The username is `neo4j`. An existing password environment variable takes precedence and
is not written back to `.env` by the installer, so set the same value in later terminals.
**The smoke DB uses `<run-directory>/source/.env` from §5.1.** When practicing, use the command
in §5.1 so variables from an earlier DB do not override the smoke credentials.

**Check the result.** Set `PY` to the Python path for the chosen `PROFILE_ARGS`. Use that
Python for subsequent tools.

```bash
case "${PROFILE_ARGS[*]}" in
  '--profile cpu') PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python" ;;
  '--profile gpu') PY="$PWD/scripts/common/bootstrap/.venv/bin/python" ;;
  *) printf '%s\n' 'Set PROFILE_ARGS from section 5.2 first.' >&2; exit 2 ;;
esac
"$PY" -m pip check
"$PY" scripts/common/bootstrap/prepare_scope.py --show
"$PY" -B scripts/common/bootstrap/run_bootstrap.py
```

`pip check` should print `No broken requirements found.`. The other commands show the
selected scope and plan without writing model or DB data or saving a new scope.

A full RAN1 plan shows `p1.prepare.agendas` after company normalization. It compares TDoc
lists and final reports for the selected meetings against the run's recorded SHAs and
prepares top-level agendas verified in the reports. Then `p1.prepare.counts` includes this
list in the expected counts for JSON-LD generation and records the counts by hash. The
installer manages the original agenda list and checks the same evidence on resume.

For normal installation, continue with the next install command printed by the plan.
Maintainers and contributors run the static source checks **after preparing packages**.
These checks use packages installed by the profile, including PyYAML.

```bash
# Source-only release candidate containing the manifest
"$PY" -B scripts/common/bootstrap/check_stage_graph.py --all --source-manifest internal_release_manifest.json
"$PY" -B scripts/common/bootstrap/check_input_stage_order.py
"$PY" -B scripts/common/data-integrity/check_stage_dataflow_order.py
```

Use `"$PY" -B scripts/common/bootstrap/check_stage_graph.py --all` for the first command only
when the Git distributor explicitly provides a separate source distribution without a
manifest. This mode checks tracked files and Git HEAD. Do not use it against a distribution
archive with no commits. Exit code 0 for the static checks establishes consistency of code,
input generation, and stage order. It does not establish completion of a data build.

The maintainer's `run_all_integrity_checks.py` runs registered validators and unit tests.
Its `dead_code` check requires a separate baseline. If it fails in a distribution because
there is no baseline, see [baseline management](../baselines/README.md#baselines-in-the-source-distribution).
Do not use `--freeze` to approve the current candidate just to continue installation.

## 7. Start the build

**Before you start.** Check the plan's selected scope, expected collection by data type,
required meetings, and resource limits. Finish the local review inputs first if the route
requires them (§5.3). Have the agent run the command printed by the plan. For a first TDoc build,
keep `--until bounded.meetings.urls`. Review the list before starting downloads with the command below.
For a long-running build, use an execution tool that can keep the process alive or an
ordinary Bash terminal. If the tool cannot keep long tasks running, ask the user to run
the same command in a terminal.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}"
```

This is the plan command without `--plan`. There is no `--run` option in `install.sh`.
It reuses the virtual environment, scope, and settings. If a stage still shows `running` or `failed`,
confirm the original process has stopped, inspect partial outputs, and follow §8 to resume with
`--retry-step stage@WG`. The real run checks the prepared
CQ meeting scope, then downloads and verifies the pinned model. If doctor reports a FAIL,
the build does not start. The runner then checks the identity of the code, scope, inputs,
and model and verifies the empty-DB requirement. It executes collection, parsing, loading,
and validation gates stage by stage.

Progress output looks like this. Stage counts, item counts, and duration depend on the scope.

```text
== 4a. 선택한 CQ의 회의 범위
CQ 회의 범위 OK · 검사 단계 …개 · 검증 대상 회의 …개
== 5. 점검(bge-m3 받기 포함)
모델 검증: … · 10개 파일 · … bytes
OK … · WARN … · FAIL 0
== 6. 구축 실행
=== p0.…@RAN1 (collect) ===
```

A stage stops when its data, semantic, or validation requirements are not met. In particular,
formal TR CSV generation requires accepted source identities, direct quotations, edited
results, complete coverage, and independent review. If the result is `unresolved` or
rejected, check the data requirements and approved agent's output for that stage. Do not
substitute an empty CSV or a fabricated `NoChange`.

**Check work-build progress.** The run saves state in `logs/common/bootstrap/state.json` and stage
output in `logs/common/bootstrap/steps/<stage>@<WG>.log`. Stages that have not started have
no log. Some model and package caches and state files are needed on resume. Keep them
while the run is in progress.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --status
```

This command uses local records to summarize stage counts, running or failed stages,
and meeting downloads. Add `--json` for a structured summary. It does not connect to the
network or DB or change state. Download and failure counts come from saved records. Actual
file SHAs are verified again on resume. `running` is the recorded state; check the original
terminal to see if the process is still active. The agent should read this summary and
any relevant error lines only, rather than repeatedly importing entire logs, meeting
lists, or state JSON. Do not start a duplicate run or switch an active run to the
background by adding `&`.

Phase 7 TS embedding for RAN1–5 reports model initialization, computation, pauses, and
uploads separately. Long-running work reports progress about every 30 seconds, and counts
increase after processing succeeds. The remaining embedding time estimate (`남은 임베딩`)
uses completed character counts and observed throughput. It includes configured pauses but
excludes initialization, uploads, and follow-up checks. Work builds default to a rest ratio
of 0 on CPU and 0.5 on CUDA. A 20-second GPU batch pauses for 10 seconds. Adjust the ratio
with `SPECTRA_GPU_REST`. CPU use can drop to zero during a pause. Check the stage log first.
Qdrant point counts increase after upload.

## 8. Stop, recover, and resume

Use the steps below if the work-build history contains a `running` or `failed` stage.
For a connection failure in a decision stage that invokes a separate CLI, see [§4.3](#agent-connection-recovery).
To rerun smoke, follow the [verification resource cleanup in §5.1](#51-verify-a-small-build-with-representative-data).

Return to the same repository root and use the same environment settings and Python.
Set `PROFILE_ARGS` and `RESOURCE_ARGS` to the original profile, target, and limits.
If the original run omitted `--target`, keep it omitted.
The commands below omit `SCOPE_ARGS` to reuse the stored scope. An older full build with
no mode field resumes under its saved contract. To change specs, meetings,
or limits, review a separate plan. Ordinary failures and forced stops may leave different
state. Use the relevant procedure below. A checkpoint records the file and DB state for
resume.

<a id="retry-work-build"></a>

### Check the failed stage and where to stop

Use `PY` from §6 to inspect saved progress. A `running` entry shows the last recorded state.
Confirm that the original process has exited before retrying.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --status
```

If setup stopped without a `running` or `failed` stage, fix the cause and repeat the original
command. Otherwise, find the actual `stage@WG` in the summary and check its log.
HTTP 403 means access was denied and 429 indicates rate limiting. For 5xx or timeouts,
check the server and connection.
Resolve the cause and compare partial outputs with the checkpoint. Use `--retry-step` only for
a `running` or `failed` stage in the current scope. The runner verifies the code, scope, initial
inputs, file hashes, and DB checkpoints before skipping completed stages.

**When retrying a partial run**, use the original working directory and code version.
Updating the code invalidates the checkpoint. The runner automatically uses the `--until`
shown by `--status` and rejects a different value. If no stop stage was recorded, pass the
original `--until` explicitly. With no saved or explicit stop stage, a successful retry
continues through the rest of the selected build.

If you narrowed the run with `run_bootstrap.py`, keep the original `--wg` and `--from` filters on retry.

For example, if the RAN1 TDoc listing in §5.2 failed, retry through the listing stage only.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${RESOURCE_ARGS[@]}" \
  --until bounded.meetings.urls --retry-step bounded.meetings.urls@RAN1
```

Once the list is ready, review the count and resource limits. To start downloading the
originals, omit both options and continue with the saved scope.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${RESOURCE_ARGS[@]}"
```

**For a full build with no stop stage**, if `p0.meetings.download@RAN1` failed, use this
command to retry and continue through the remaining stages.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" "${RESOURCE_ARGS[@]}" \
  --retry-step p0.meetings.download@RAN1
```

### After a forced stop or output change, automatic resume may be refused

If `Ctrl+C`, terminal closure, or power loss changes files or the DB before the latest
checkpoint is saved, even `--retry-step` can refuse. Do not delete `state.json` or edit it
to say `done`. Compare the current code, data, and stage log with the last checkpoint. Recover
with the maintainer or build again with fresh source and an independent DB. Keep the original
data, DB, and state until you decide on recovery.

If a lock error reports another installation or scope preparation, check the original
terminal first. Do not run the installer twice against a checkout. Removing a lock file does
not release a lock held by an active process.

### Distinguish partial execution from inspecting a plan

To run only through a stage, use the installer's `--until <stage>`. Pass the same profile,
scope, and resource limits for the first partial run as in §5.2 to preserve preparation of
the virtual environment, model, and settings. Even when stopping at the originals or KG, the
installer prepares packages and the pinned model and checks the environment. `--from <stage>`
belongs to the runner and is not supported by the installer. The examples below inspect the
plan and CQ scope up to meeting-list preparation for a prepared full work build.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --until p0.prepare.meetings
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --until p0.prepare.meetings --check-scope
```

Use the data-specific stage IDs for bounded TS/TR builds.

| Stop after | TS | TR |
|---|---|---|
| Source conversion | `bounded.ts.transform` | `bounded.tr.transform` |
| KG loading | `bounded.ts.load` | `bounded.tr.load` |
| VDB construction and scope checks | `bounded.ts.cq` | `bounded.tr.cq` |

For example, inspect the plan through TS conversion with these commands.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --until bounded.ts.transform
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --until bounded.ts.transform --check-scope
```

If both TS and TR are selected, TR stages follow TS stages. `--until` also includes earlier
selected stages. For example, all TS stages come before `bounded.tr.transform`. If you stop
at `bounded.ts.cq`, TR remains to be done. If you only need the KG, consider selecting either
TS or TR by itself and running through its `load` stage.

Each pair of example commands only inspects the plan and CQ scope. Use the installer's
`--until` for an actual partial run and the [appropriate command in §8](#retry-work-build) to resume.
To invoke the runner directly for an existing build, first check the prepared model,
prerequisite artifacts, and the original profile and resource policy environment variables,
then add `--execute` to the reviewed arguments. Do not pass `--check-scope` with it. A run
that stops before CQs does not pass later CQs. To confirm build completion, check all original
stages and gates within the chosen scope.

## 9. Confirm completion and start using the features

Check smoke completion, sources, and outputs against the fixed inputs and run result in §5.1.
The stage and CQ checks below apply to the work build selected in §5.2. For a bounded build,
check the selected data's dedicated stage graph and scope CQs. For a full work build, check
the regular full stage list and authored CQs.

The runner's final message, `고른 단계를 모두 끝냈다.`, means **this run's selected stages**
finished. Check the full scope and feature completion with the commands and results below.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py
"$PY" -B scripts/common/bootstrap/doctor.py --no-network
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
curl --fail --silent --show-error --noproxy localhost,127.0.0.1 http://localhost:6333/collections
```

**Check the results for your work scope.**

1. Verify that all selected stages in the plan are `done` and doctor shows `FAIL 0`.
2. Check containers and collections for the chosen WGs and actual node, relationship, and point counts.
3. Read the authored CQ and gate logs and their JSON or reports, and record the original inputs downloaded and the scope of verification.

Record a partial run only through the stage it reached. An existing collection and a passed
authored CQ are separate results.

| Output | Location and meaning |
|---|---|
| Downloaded, unpacked, and parsed originals | Selected partitions under `data/` and `vectordb/parsed/` |
| Ontology inputs, intermediate files, and outputs | `ontology/input/`, `ontology/intermediate/`, and `ontology/output/` |
| Neo4j | RAN1–5 Bolt 7687–7691 and HTTP 7474–7478. TSG_RAN Bolt 7692 and HTTP 7479 |
| Qdrant | HTTP 6333 and gRPC 6334. Collections store local embeddings (1,024 dimensions with the default model) |
| Persistent DB data | Docker named volumes in daemon storage outside the source folder |
| Installation and stage records | `logs/common/bootstrap/` contains the scope, state, stage logs, and generation and loading records produced during the build |

Confirm a bounded build using the identities of the selected originals, KG, and VDB and the
scope checks. When comparing with a full build, match original SHAs for common specs and
releases, parsed sections, chunks, metadata, embedding model and revision, processing rules,
and search filters. Check processing of common data and whole-corpus search performance
separately against actual artifacts and retrieval results. A different candidate set can
change rankings and the range of evidence available to answer. Compare duration, memory, and
storage with measurements taken under the same conditions.

Bit-for-bit vector equality is not a completion criterion even for identical originals.
Compare source and model hashes, graph and collection identities and counts, and authored
CQ and evidence checks. Establish new counts and maximum observed times for a whole WG
from its actual build run.

After confirming the build, see the [user manual](internal_user_manual.md) and
[agent guide](internal_agent_guide.md). Create a task pack with the installed virtual
environment's Python and work through it in the current session. Read inputs and draft your
analysis, then run feature-specific checks, get an independent review, and record the final
result. For a report waiting for a judgment or marked `PENDING`, check which inputs the agent
should produce and where the response belongs. Connect a separate CLI only if you choose
automatic delegation. Follow the relevant feature document for the detailed procedure and outputs.


## 10. Troubleshoot problems

| Symptom | What to check and do |
|---|---|
| `Repository not found`, 401, or 403 from a private Git repository | Check the actual URL, invitation acceptance and read access, and the account and saved credentials Git uses in WSL. Check organization SSO approval if applicable. See [GitHub's clone error guide](https://docs.github.com/en/enterprise-cloud%40latest/repositories/creating-and-managing-repositories/troubleshooting-cloning-errors) |
| `No module named yaml` or similar | Prepare the virtual environment with the smoke plan in §5.1 or the work build plan (`--plan`) in §6. Re-run package-dependent tools using the profile's `"$PY"`. Run smoke preview with system Python |
| `StopIteration` and project root detection fails | Check the directory root and whether `.git` exists. Extract the official archive again with hidden files intact or use `git clone` |
| Python version warning or refusal | Check `PYTHON=python3.10` and the actual Python version in the selected virtual environment. Review the resume contract before changing the environment of a started build |
| Virtual environment creation fails | Check that `python3.10-venv` is installed and that there is disk space and write access |
| Package transfer interrupted | `Attempting to resume incomplete download` reports automatic resume. Check `pip-check` after installation. If failures repeat, check the company CA, proxy, and `PIP_CERT` and retry with the same pinned package list and cache. Use `SPECTRA_PYTHON_DOWNLOAD_MODE=bounded` to choose hash-verified downloads and a wheelhouse-based install |
| `range_status_200` during wheel download | A proxy can return the entire file (HTTP 200) to a partial download request. For hash-verified downloads, the default `auto` switches to a full download without Range. To select full downloads from the start, follow the [complete examples and checks](#wheel-full-download) |
| Model download with aria2 fails or a Range request returns HTTP 200 | Automatic download switches to HTTP if aria2 fails and requests the whole file again if the proxy ignores Range. It verifies size and the pinned hash before caching. Retry a failed or interrupted transfer with the same revision and cache |
| Separate approved CLI reports FAIL | Follow the [configuration, connection, and recovery checks in §4.3](#agent-connection-recovery). Retry the affected decision stage using its record as described in §8 |
| `scripts/common/bootstrap/install.sh: No such file or directory` | Use `pwd` and go to the repository root of the source you received. Once `test -f scripts/common/bootstrap/install.sh` succeeds, retry the command |
| Release source path, size, or content mismatch | Use the [distribution source check](#release-source-check) to verify the actual folder and failed file. Keep existing work and retry in a new folder |
| Official TS ZIP download failure (`공식 TS ZIP 다운로드 실패`) or, in an older version, `official TS pinned bytes mismatch` | This is a 3GPP download problem after the distribution-source check. Review the HTTP status, byte count, and response, then check the company proxy or connection and retry with the same pinned input |
| First setup exits after prompting for scope, mode, or data type | Choose one of [the shared setup and examples in §5.2](#bounded-examples). Use `--build-mode bounded` with the WG, spec, and release for TS/TR, or the required input for another type. Keep required options when retrying. For the connection check, use `--smoke` in §5.1 |
| Invalid spec number or `--spec RAN1:38` rejected | Use an exact number, such as `--spec RAN1:38.214`, or select with `--document RAN1:TS:38.214:18`. Check the spec, WG, and release you need before copying example values. This check is separate from Docker connectivity |
| Required WG is missing from the scope | Select RAN1–5 together with TSG_RAN. Each RAN WG can be chosen independently. If a build already started, plan a new scope in a separate environment |
| Required CQ meeting is missing | Look up the reported authored CQ and meeting number. Include required meetings for a full run. Distinguish testing some stages from passing all CQs |
| `CONNECT HTTP 407` or `HTTP 407` for the 3GPP meeting list | The proxy requested authentication. Response headers can be unavailable when the HTTPS tunnel request is rejected. Start by checking the approved proxy address and authentication method |
| HTTP 401 or 403 for the 3GPP meeting list | 401 requests authentication and 403 denies access. Status and some headers alone cannot establish whether the response came from the source or company proxy. The diagnostic reports presence of authentication and server headers without their values. Check the company's approved way to connect and whether access to the URL is available |
| TLS error for 3GPP, ETSI, or model downloads | Check CA, proxy, and company access policy. Repair the trust path without using `verify=False` or turning off certificate validation |
| Timeout on the 3GPP meeting list | The connection or response did not complete within the limit. Verify approved proxy settings and network status in the same session, then retry the same request |
| `permission denied` on `docker.sock` or doctor reports `FAIL docker daemon` | Check `id -nG` and plain `docker info` in the same session. For Engine, [reopen the session and check UID/GID](#docker-group-session), then run from the new terminal or agent. Do not wrap the install command in `sg/newgrp`. For Desktop, check WSL Integration |
| `process with PID … is still running` | Stop trying to start a new daemon and check `pgrep -a -x dockerd` and the shutdown log. Skip starting if a daemon is active. After an orderly shutdown and once the PID is gone, start it from one terminal only. Do not bypass this by deleting PID files or stopping all processes |
| `Cannot connect to the Docker daemon` | Check the context, `DOCKER_HOST`, and [daemon startup for your Docker route](#22-connect-docker). Recheck plain `docker info` from the session that will run the installer |
| `service docker: unrecognized service` or `System has not been booted with systemd` | Do not infer the installation or service manager from these errors alone. Check `cat /proc/1/comm`, the current Docker connection, and daemon status, then select the [applicable management route in §2.2](#docker-daemon-start). Leave an active daemon running |
| `curl (35)` or connection reset with `download.docker.com` or `get.docker.com` | Check company CA, proxy, and access policy. Use `docker.io` and `docker-compose-v2` from the [Ubuntu repository route](#docker-engine-wsl). Check Docker Hub image downloads separately |
| `Unable to locate package docker-compose-v2` or no installation candidate | Check whether your internal Ubuntu mirror provides `jammy-updates` and `universe`. Ask your administrator to prepare a repository that matches the OS |
| Docker image download failure or registry connection reset | Successful shell `curl` does not verify daemon connectivity. With Engine, check the systemd drop-in or manual `sudo env` procedure in [§4.1](#41-network-destinations-and-proxy) and the daemon CA in [§4.2](#42-add-the-company-ca-to-the-trust-store). Keep the pinned image digest |
| `TLS handshake timeout` | Distinguish a timeout from certificate verification failure. A valid proxy and CA can still have a slow first connection. Follow the [pinned image download procedure](#optional-early-check-for-the-pinned-image-downloads) and retry the same digest once. If it repeats, inspect the daemon's connection path |
| Image download command, volume preparation container, or ownership change command failed (`이미지 수신 명령 실패`, `볼륨 준비 컨테이너 실행 실패`, or `소유권 변경 명령 실패`) | Read the Docker details and failed stage. Do not treat an image failure as a file ownership issue. Check volume, UID/GID, and write access only if `chown` failed |
| Docker Hub `429` or `Too Many Requests` | Check account authentication and rate limits in [Docker's troubleshooting guide](https://docs.docker.com/docker-hub/troubleshoot/) and leave time between retries. Keep the pinned digest with a company-approved registry mirror. For another smoke run, follow the dedicated resource cleanup in §5.1 |
| Neo4j `authentication failure` | Use **`source/.env` in that smoke run's folder**, not the distribution's root `.env`. For a work DB, check the work checkout's settings. Prior variables such as `NEO4J_PASSWORD` can take precedence, so check the [feature launch procedure in §5.1](#51-verify-a-small-build-with-representative-data). Do not share the password |
| Local Qdrant connection failure | Check Docker and confirm `no_proxy` includes `localhost,127.0.0.1` |
| Vector loading reports no chunks with text (`본문이 있는 청크가 없습니다`) | Check the selection, parsed text, and input paths. TS, CR, and TR loaders reject inputs with no text before loading. They handle a valid resume when every point is already loaded separately |
| Selected TR parsing failure or missing Phase 5 metadata (`선택한 TR 파싱 실패` or `선택한 TR의 Phase-5 메타데이터가 없습니다`) | Check the body DOCX of the selected TR and Phase 5 parse and load results. Provide missing inputs and rerun from Phase 5. This check preserves existing outputs when it stops |
| Existing DB, container, or volume found on first run | Use a fresh PC or independent daemon and network. A different folder or deleting an existing volume does not resolve the isolation requirement |
| CUDA unavailable warning (`CUDA 없음`) | Decide whether to use CPU. For GPU, check the Windows driver, GPU availability inside WSL, and `nvidia-smi` |
| `Killed` or exit code 137 | Check when it happened, the stage log, and Windows and WSL resources. If it followed a Neo4j stop, inspect `.State.OOMKilled` with `docker inspect` and check the shutdown log to distinguish an expired grace period. Use `docker stop -t 60`. If memory was exhausted, adjust batch size, workers, or allocation and use the checkpoint recovery in §8 |
| TR `unresolved` or independent review rejection | Obtain the required approved CRs, meeting decisions, and edited TS originals and retry validation in the input generation stage. Do not relax the decision by hand |
| Checkpoint or input SHA mismatch | Review the last stage and changes to the scope, code, and data. Recover based on the cause or rebuild in an isolated environment instead of editing state to skip the check |

<a id="wheel-full-download"></a>

### 10.1 Download packages through a proxy without Range requests

Change the package transfer method **without changing the selected data, target, profile, or resource limits**.
Check the OS, Docker, CA, and proxy setup in §§2–4, then move to the source checkout's root from Bash
in Ubuntu or Linux. These personal PC examples use the CPU **for planning one TS or the TDocs of one
meeting for the first time, or for preparing the same scope again after a package download
failure**. Choose one and substitute your spec, release, meeting folder, and resource values.
If you already selected a scope and command, **add only the two environment variables below**.
For a final meeting report, keep `--data-kind meetings` and your meeting selection from the
[meeting report example](#bounded-reports).

**Plan and set up one specification, TS 38.214 Release 18.**

```bash
SPECTRA_PYTHON_DOWNLOAD_MODE=bounded \
SPECTRA_WHEEL_DOWNLOAD_MODE=full \
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --plan --target pc --profile cpu --scope RAN1 --build-mode bounded \
  --data-kind TS --spec RAN1:38.214 --release 18 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

**Plan and set up TDoc text for one RAN1 meeting, `TSGR1_121`.**
This route processes all contribution text in the selected folder. One meeting may have
thousands of documents. Check the actual folder, download list, and budget with the
[TDoc selection guide](#bounded-tdocs).

```bash
SPECTRA_PYTHON_DOWNLOAD_MODE=bounded \
SPECTRA_WHEEL_DOWNLOAD_MODE=full \
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --plan --target pc --profile cpu --scope RAN1 --build-mode bounded \
  --data-kind tdoc --meeting RAN1:TSGR1_121 --min-company-tdocs 1 \
  --until bounded.meetings.urls \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

`SPECTRA_PYTHON_DOWNLOAD_MODE=bounded` selects installation from a verified wheelhouse.
`SPECTRA_WHEEL_DOWNLOAD_MODE=full` downloads wheels without Range requests. File size, SHA,
and TLS checks and resource limits still apply. Completed wheels are verified and reused.
An interrupted full transfer restarts from the beginning of that file. Existing partial
Range files are preserved and the installer checks for room to keep both.
If you were preparing the smoke test in §5.1, add just these two variables to the same
`--smoke` command.

**Check the result.** For the TS and TDoc setup examples, look for
`python_packages_installed_pip_check_pass` and the final plan output
(`6. 계획(구축 작업 미실행)`). This command prepares packages, settings, and scope.
Model and source downloads and DB construction happen during the actual run in §7.
For a model that is not yet cached, it tells you the model will be downloaded during
the build. For a `FAIL`, check which item in §6 failed. With `--smoke --plan`, check the
fixed input plan and a `PLANNED` value for `phase_coverage`. Keep the variables for the
actual `--smoke` command in [§5.1](#51-verify-a-small-build-with-representative-data).

When the plan and limits are confirmed, keep the same variables, profile, scope, and
resource options and **remove only `--plan` from the selected command**. The actual TS
build command is:

```bash
SPECTRA_PYTHON_DOWNLOAD_MODE=bounded \
SPECTRA_WHEEL_DOWNLOAD_MODE=full \
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --target pc --profile cpu --scope RAN1 --build-mode bounded \
  --data-kind TS --spec RAN1:38.214 --release 18 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

The TDoc example stops after listing the files. Review the count and resource limits. To download
the documents, repeat the command below with only `--until bounded.meetings.urls` removed.

```bash
SPECTRA_PYTHON_DOWNLOAD_MODE=bounded \
SPECTRA_WHEEL_DOWNLOAD_MODE=full \
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --target pc --profile cpu --scope RAN1 --build-mode bounded \
  --data-kind tdoc --meeting RAN1:TSGR1_121 --min-company-tdocs 1 \
  --until bounded.meetings.urls \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

If it fails, identify the stage and error in the table above. Follow §8 to resume a started
build. Keep the saved scope, state, and resume files while you address the cause.

When asking for help, remove passwords and tokens from the command you share. Include your
selected scope, Python and OS versions, failed `stage@WG`, the stage error, and the run record
path. Do not paste `.env`, authentication files, or entire originals with an error message.
