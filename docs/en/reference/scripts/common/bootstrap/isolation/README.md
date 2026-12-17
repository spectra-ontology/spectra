# Rehearse installation on a clean Ubuntu environment

**English** · [한국어](../../../../../../../scripts/common/bootstrap/isolation/README.md)

`../isolated_smoke.py` creates a Docker daemon and an Ubuntu 22.04 runner isolated from the current environment. By default it prints a plan only.

```bash
python3 -B scripts/common/bootstrap/isolated_smoke.py
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step prepare
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step install-python
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step status
```

For a separate trial, specify both a fresh `--prefix spectra-other-run` and a different `--receipt logs/common/bootstrap/.../receipt.json`. Initial preparation refuses existing volumes of the same names. Use `status` to inspect prior preparation. On a failed download, review the receipt and step log. `finish-prepare` resumes only if the initial isolation proof is recorded and both the daemon and repository are still empty.

The outer container runs in privileged mode for nested Docker and receives two new named volumes. The helper does not mount host paths, attach the host Docker socket, join the host network, or publish host ports. It starts with `network=none` to prove that the daemon is empty and has its own network namespace. It then recreates only that empty container in bridge mode for downloads, retaining both volumes.

The inner Ubuntu runner receives only the outer Docker-in-Docker (DinD) container's `/work` and its **new DinD socket**. The runner's `network=host` refers to the DinD namespace, so `localhost` reaches the services inside that environment. The existing host Neo4j and Qdrant endpoints and socket are not passed through.

The inner daemon uses `10.253.0.1/24` for its default bridge and assigns `/24` subnets from `10.252.0.0/16` to additional networks. If both the outer and inner bridges use `172.17.0.0/16`, routing to downloads or internal services can fail. If the organization already routes the trial ranges, adjust the ranges before creating the trial.

A `/workspace` alias for `/work` inside DinD makes the Compose bind source resolve to the same named volume. A bind-mount probe compares file hashes to verify that the runner and daemon resolve identical `/workspace/...` paths to the same content.

The [Ubuntu Dockerfile](../../../../../../../scripts/common/bootstrap/isolation/ubuntu2204.Dockerfile.txt) uses an empty build context and installs Python 3.10, LibreOffice with `python3-uno`, libarchive, development headers, the Docker CLI, and Compose. The `install-python` step copies only `requirements.txt` and the installer sources listed in `PYTHON_SOURCE_PATHS` to the new volume and verifies each file's SHA-256 digest. The original `.env`, virtual environment, model cache, corpus, and databases stay on the host. It installs the pinned pip version in a separate virtual environment and uses `--profile cpu` for both package installation and verification. The CPU-only PyTorch wheel targets CPython 3.10 on Linux x86_64.

With `SPECTRA_PYTHON_DOWNLOAD_MODE` set to the default `auto` or to `bounded`, the installer verifies and caches the official CPU wheel before resolving dependencies, then verifies and installs the remaining wheels. The `pip` mode also uses the pinned official CPU wheel for PyTorch. The inventory at `/workspace/python-package-inventory.json` records the installed packages and the result of `pip check`.

For a network with its own CA, start a new trial with `prepare --ca-cert`. Before any Docker operation the helper checks the public PEM format, expiration, and 1 MiB size limit and records its content hash and installation order. Only the public CA certificate is retained with the receipt. Private keys and unrelated content are refused.

```bash
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step prepare --ca-cert /approved/public-ca.crt
python3 -B scripts/common/bootstrap/isolated_smoke.py --execute --step install-python
```

After the initial `network=none` check, `docker create` prepares the online DinD container. `docker cp` provides the approved public CA and the hash-verifying entry point. The helper registers trust in the system and Docker Hub registry before starting `dockerd`, then installs the identical CA in the Ubuntu runner. TLS verification stays enabled. A prior empty-daemon trial using this sequence directly downloaded the pinned Neo4j and Qdrant images and matched their RepoDigests.

`finish-prepare` revalidates the recorded CA and follows the same installation order. If supplied again, `--ca-cert` must match the stored digest. Resume refuses a changed CA or install order, a damaged or symlinked staged certificate, and adding a CA to a preparation started without one. Change certificates in a fresh trial with a new prefix and receipt.

After CA installation, the helper's pip, requests, and SSL calls use `/etc/ssl/certs/ca-certificates.crt` inside the runner. For commands run manually inside that environment, set `PIP_CERT`, `REQUESTS_CA_BUNDLE`, and `SSL_CERT_FILE` to the same path. Do not pass the original computer's cert paths or environment file.

For an existing runner, `--step trust-ca --ca-cert /approved/public-ca.crt` registers a public CA. It does not restart existing daemons or services, so a running daemon may retain its old trust configuration. A validated archive import and a direct pull after CA registration before startup are separate outcomes, recorded in their respective receipts.

The helper installs pinned pip 26.2.2 first and enables resuming large wheels with `PIP_DEFAULT_TIMEOUT=120` and `PIP_RESUME_RETRIES=10`. The observed transfer interruption with fresh Ubuntu's pip 22.0.2 and the later install outcome are logged separately. The Hugging Face cache is a new directory at `/workspace/hf-home`.

If a wheel transfer stops, retry **inside the runner prepared by `install-python`** with the same CPU profile and cache. Set `SPECTRA_BOOTSTRAP_TOOLS` to `python_bootstrap_source.runner_root` from the host receipt. The commands use the verified installer sources and `requirements.txt` in that directory.

```bash
PY=/workspace/preflight-venv/bin/python
: "${SPECTRA_BOOTSTRAP_TOOLS:?Set this to python_bootstrap_source.runner_root from the receipt}"
tools="$SPECTRA_BOOTSTRAP_TOOLS/scripts/common/bootstrap"
"$PY" -B "$tools/install_python_packages.py" --profile cpu --mode bounded --execute \
  --cache-root /workspace/python-downloads &&
"$PY" -B "$tools/collect_python_inventory.py" --profile cpu \
  --output /workspace/python-package-inventory.json
```

The model downloader also supports bounded HTTPS while retaining the pinned file list and content digests. Run the next command **from the repository root inside the runner, after copying in a separate source bundle**. `download_pinned_model.py` is not among the files copied for Python installation. It keeps the existing branch ref, creates the pinned commit snapshot and relative blob links, and uses the same per-blob locks as Hugging Face. On resume it rechecks the bytes of completed pieces.

```bash
python -B scripts/common/bootstrap/download_pinned_model.py --execute --transport http-range --connections 8 --cache-dir /workspace/hf-home/hub --receipt /workspace/model-download-receipt.json
```

With `--transport auto`, aria2 goes first when installed, followed on transfer failure by bounded HTTPS with a separate journal. Without aria2 it uses bounded HTTPS directly. Explicit `aria2`, `http-range`, and `huggingface` profiles select their named transports. A complete snapshot with the pinned digests is rechecked and reused without network requests. TLS verification stays enabled in all modes. The dependency inventory records only package name, version, license expression, classifiers, and license filenames, without author details or user paths.

Copying the source bundle, collecting documents, downloading the model, building the graph, and acceptance testing answers are separate stages after initial preparation. Evaluate them against actual run records and input hashes. The initial profile exercises CPU. Verify GPU passthrough and CUDA in a separate run.

The default receipt is `logs/common/bootstrap/deployment-prep/isolation/receipt.json`; step logs are kept beside it. New volumes remain available after an interruption for investigation. The tool performs no external deployment or upload.
