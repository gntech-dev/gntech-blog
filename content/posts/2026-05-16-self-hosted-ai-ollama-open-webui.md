---
title: "Private Local AI — Deploy Ollama and Open WebUI with Docker Compose"
description: "Deploy a private local AI chat service with Ollama and Open WebUI, bootstrap its administrator over SSH, add optional NVIDIA acceleration, and rehearse data recovery."
date: 2026-05-16T12:00:00-04:00
lastmod: 2026-12-03T18:00:00-04:00
draft: false
tags: [docker, homelab, linux, local-ai, security]
keywords: [Ollama Docker Compose, private Open WebUI, local AI backup restore, NVIDIA Ollama]
summary: "A CPU-first local chat deployment with a private Ollama API, SSH access, versioned images, optional NVIDIA acceleration, and a stopped-data backup and recovery workflow."
cover:
  image: "/images/posts/local-ai/cover.webp"
  alt: "Editorial illustration of a compact inference server and laptop beneath a glowing neural lattice enclosed in a transparent sphere."
  caption: "AI-generated editorial artwork, not a deployment screenshot or technical diagram."
  relative: false
---

A local model is useful for explaining a sanitized configuration, drafting a shell command, or summarizing an incident note without sending that prompt to a cloud inference provider. The service still needs ordinary infrastructure care: controlled access, persistent state, predictable updates, and a backup you can restore.

This guide deploys Ollama for inference and Open WebUI for authenticated browser chat. Start on CPU, verify a real conversation, and add an NVIDIA GPU only after the basic path works. Access stays inside an SSH tunnel; neither a public hostname nor a router port forward is required.

## Scope and evidence

The target is a **fresh Ubuntu 24.04 LTS x86-64 server or VM**, rootful Docker Engine **28 or newer**, and the Compose v2 plugin. Use a maintained patch release of Docker: older engines have a documented localhost-publishing limitation. Docker Desktop, rootless Docker, AMD/Intel acceleration, and Proxmox PCIe passthrough are separate configurations. If using a VM, its operating system must already see any optional GPU.

On December 3, 2026, upstream release metadata identified **Ollama 0.40.19** and **Open WebUI 0.13.5** as the latest stable releases. Their configuration source and official documentation were reviewed for this revision. The small `llama3.2:3b` model is an intentionally established smoke-test model, not a claim that it is the best current coding model.

**Validation boundary:** publishing and source checks do not run this deployment. First-account creation, model inference on the selected hardware, NVIDIA coexistence, restart persistence, and application recovery still require the acceptance steps below. No throughput, hardware isolation, or end-to-end lab success is claimed.

## The private connection path

![An SSH tunnel carries browser traffic to a loopback WebUI port; WebUI reaches Ollama on a Docker bridge, and each service has a separate persistent data directory.](/images/posts/local-ai/architecture.svg)

| Component | Reachability and state |
|---|---|
| Open WebUI | Host `127.0.0.1:3000` forwards to container port 8080. Its database, chats, and uploads persist under `data/webui`. |
| Ollama | Port 11434 is available to WebUI on the project bridge, with **no published host port**. Model files persist under `data/ollama`. |
| Administrator | SSH authentication protects the tunnel; WebUI login protects the application. |

Ollama's local API is not an authenticated multi-user gateway. Containers on the same bridge and privileged host administrators can reach it; this design does not isolate mutually untrusted workloads. The bridge allows outbound downloads. Disabling cloud inference does not make the host air-gapped: image/model downloads, optional integrations, and administrator changes can still use the network.

## Prepare a fresh project

Install [Docker Engine and the Compose plugin](https://docs.docker.com/engine/install/ubuntu/) first. Have SSH access, Bash, `curl`, Python 3, OpenSSL, and space for container images, a roughly 2 GB model download, and a second copy of all data for recovery. A practical starting allocation is 4 vCPU, 16 GiB RAM and 40 GiB free disk; these are planning allowances, not measured minimums. Longer context and larger models need more memory.

Run the server commands in a **root Bash shell**, targeting the intended local Docker daemon. Docker administration is effectively host administration.

```bash
docker context show
docker version
docker compose version
install -d -m 0700 /opt/gntech/local-ai
cd /opt/gntech/local-ai
umask 077
install -d -m 0700 data/ollama data/webui
```

This is a new deployment, not a migration over an existing named-volume installation. Preserve any existing WebUI database and secret before changing its mounts.

Create `.env` **once**. Do not rerun this block over an established secret:

```bash
test ! -e .env || { echo 'Existing .env: stop and inspect it'; exit 1; }
{
  printf 'OLLAMA_IMAGE=ollama/ollama:0.40.19\n'
  printf 'WEBUI_IMAGE=ghcr.io/open-webui/open-webui:v0.13.5\n'
  printf 'WEBUI_PORT=3000\n'
  printf 'WEBUI_SECRET_KEY=%s\n' "$(openssl rand -hex 32)"
} > .env
chmod 0600 .env
```

Keep `.env` out of Git and support logs. Its key is stable application state; back it up with the database. Environment variables remain visible to Docker administrators. File permissions do not hide them from root or from someone who controls the daemon.

Save this as `compose.yaml`:

```yaml
services:
  ollama:
    image: ${OLLAMA_IMAGE:?Set OLLAMA_IMAGE in .env}
    restart: unless-stopped
    environment:
      OLLAMA_HOST: "0.0.0.0:11434"
      OLLAMA_NO_CLOUD: "1"
      OLLAMA_CONTEXT_LENGTH: "4096"
      OLLAMA_NUM_PARALLEL: "1"
      OLLAMA_KEEP_ALIVE: "30s"
    volumes:
      - ./data/ollama:/root/.ollama
    cpus: 4.0
    mem_limit: 8g
    logging:
      driver: local

  open-webui:
    image: ${WEBUI_IMAGE:?Set WEBUI_IMAGE in .env}
    restart: unless-stopped
    depends_on:
      - ollama
    ports:
      - "127.0.0.1:${WEBUI_PORT:-3000}:8080"
    environment:
      OLLAMA_BASE_URL: "http://ollama:11434"
      ENABLE_OPENAI_API: "false"
      WEBUI_AUTH: "true"
      ENABLE_SIGNUP: "false"
      WEBUI_SECRET_KEY: ${WEBUI_SECRET_KEY:?Set a persistent secret in .env}
    volumes:
      - ./data/webui:/app/backend/data
    cpus: 2.0
    mem_limit: 4g
    logging:
      driver: local
```

`OLLAMA_HOST` binds **inside the container**, so WebUI can reach it; it does not publish a host port. Keep that distinction when troubleshooting. The small context and one parallel request limit initial demand, and the short keep-alive releases idle model memory sooner. Clients can request other context sizes, so these are defaults rather than a resource security policy.

The CPU/RAM limits protect host capacity but are not GPU quotas. There is no GPU memory reservation for Plex or another workload. Use a dedicated inference host if their service guarantees matter.

The official [WebUI environment reference](https://docs.openwebui.com/reference/env-configuration/) distinguishes settings saved in the database from ordinary environment variables. Leave persistent configuration enabled here. Later, inspect the admin settings as well as `.env`; changing an environment default may not override a saved setting. Do not turn off all persistent configuration merely to fix one connection.

## Pull, pin, and start

First validate interpolation without printing the secret, then pull the selected release tags:

```bash
docker compose config --quiet
docker compose pull
```

For an immutable deployment record, replace the tags in `.env` with the digests of the images just pulled. This resolves registry content; it is not publisher-signature verification:

```bash
(
set -e
ollama_ref=$(docker image inspect ollama/ollama:0.40.19 --format '{{index .RepoDigests 0}}')
webui_ref=$(docker image inspect ghcr.io/open-webui/open-webui:v0.13.5 --format '{{index .RepoDigests 0}}')
[[ "$ollama_ref" == ollama/ollama@sha256:* ]]
[[ "$webui_ref" == ghcr.io/open-webui/open-webui@sha256:* ]]
sed -i "s|^OLLAMA_IMAGE=.*|OLLAMA_IMAGE=$ollama_ref|; s|^WEBUI_IMAGE=.*|WEBUI_IMAGE=$webui_ref|" .env
)
docker compose config --quiet
docker compose up -d
docker compose ps
docker compose logs --tail=80 ollama open-webui
```

Run the blocks in order and stop if a command fails. `depends_on` orders startup but does not certify Ollama readiness. Initial WebUI startup can take time; a running container alone is not acceptance. Retry these probes after checking logs:

```bash
curl --fail --silent --show-error http://127.0.0.1:3000/health
docker compose exec ollama ollama list
docker compose port open-webui 8080
docker compose port ollama 11434
```

The WebUI mapping must report `127.0.0.1:3000`. Ollama must have **no host mapping**; the final command may exit nonzero because no port is published. Inspect `docker compose ps` too. From another LAN machine, `http://SERVER_LAN_IP:3000` must be unreachable. If it responds, investigate other containers, proxies, and Docker publishing rules before entering credentials. A UFW deny rule is not a substitute for checking Docker's actual port bindings.

## Bootstrap the administrator and complete a chat

On your workstation, replace the example SSH destination with your real account and host:

```bash
ssh -N -o ExitOnForwardFailure=yes \
  -L 3000:127.0.0.1:3000 ops@ai-server.example.net
```

Open `http://127.0.0.1:3000` on that workstation while SSH stays connected. In the selected WebUI release, the first account becomes administrator even with `ENABLE_SIGNUP=false`; subsequent self-registration is refused. That behavior is confirmed in the [versioned signup handler](https://github.com/open-webui/open-webui/blob/v0.13.5/backend/open_webui/routers/auths.py). Create your admin account through this private path before considering broader access. Use a unique password and store it in your password manager.

Back on the server, download and identify the local model:

```bash
cd /opt/gntech/local-ai
docker compose exec ollama ollama pull llama3.2:3b
docker compose exec ollama ollama list
docker compose exec ollama ollama show llama3.2:3b
```

Review the model's [license and metadata](https://ollama.com/library/llama3.2:3b). Record its model ID from `ollama list`; a model tag can change independently of the container image.

Test generation **from the WebUI container to Ollama**, without exposing the API to the host:

```bash
docker compose exec -T open-webui python - <<'PYTEST'
import json
from urllib.request import Request, urlopen
payload = {
    "model": "llama3.2:3b",
    "prompt": "Explain what a Linux bridge does in two sentences.",
    "stream": False,
    "options": {"num_ctx": 4096, "num_predict": 128},
}
request = Request("http://ollama:11434/api/generate",
                  data=json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"})
with urlopen(request, timeout=300) as response:
    result = json.load(response)
assert result.get("done") and result.get("response", "").strip(), result
print(result["response"])
PYTEST
```

This checks bridge DNS, backend reachability, and a completed inference request. It does **not** verify WebUI authentication or its model configuration. In the browser, refresh the model picker, select `llama3.2:3b`, and ask the same question. Confirm that the response completes and the conversation appears in history. If the picker is empty, inspect the admin connection settings for `http://ollama:11434`; `localhost` there would refer to WebUI's own container.

Sign out and confirm that a private browser window requires login. Try the registration route and confirm it cannot create a second account. Then recreate the containers and repeat login, model selection, and opening the saved chat:

```bash
docker compose up -d --force-recreate
```

This tests container recreation against persistent mounts. After a planned host reboot, repeat these checks to verify Docker startup and the restart policy as well. An intentionally stopped container under `unless-stopped` stays stopped until started again.

## Optional: enable one NVIDIA GPU

Skip this section for CPU use. The host must already have a supported NVIDIA driver and a working `nvidia-smi`. Follow [NVIDIA's installation guide](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) to install Container Toolkit **1.20.2** and its matching packages. Check the selected GPU against [Ollama's hardware support](https://docs.ollama.com/gpu); VRAM alone does not establish compatibility.

Configuring the runtime changes Docker's daemon configuration and requires a daemon restart. Schedule that restart around other containers, and preserve `/etc/docker/daemon.json` if it already exists:

```bash
nvidia-smi
nvidia-ctk --version
if [ -f /etc/docker/daemon.json ]; then
  cp -a /etc/docker/daemon.json /etc/docker/daemon.json.before-local-ai
fi
nvidia-ctk runtime configure --runtime=docker
systemctl restart docker
```

Save `compose.gpu.yaml` in the project directory. This grants Ollama one GPU using [Compose's native device reservation](https://docs.docker.com/compose/how-tos/gpu-support/):

```yaml
services:
  ollama:
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

On a multi-GPU host, replace `count: 1` with `device_ids: ["YOUR_GPU_UUID"]` from `nvidia-smi -L`; do not set both. Persist the override selection in `.env` so later backups, restarts, and updates use the same Compose files:

```bash
cd /opt/gntech/local-ai
# Add once; edit an existing COMPOSE_FILE entry instead of duplicating it.
printf 'COMPOSE_FILE=compose.yaml:compose.gpu.yaml\n' >> .env
docker compose config --quiet
docker compose up -d ollama
docker compose exec ollama ollama run llama3.2:3b 'Explain a VLAN in two sentences.'
docker compose exec ollama ollama ps
nvidia-smi
```

Inspect `ollama ps` promptly, before the 30-second idle unload. Its processor column distinguishes CPU, GPU, and mixed placement. Repeat browser chat; seeing a GPU in `nvidia-smi` alone does not prove that inference used it. Larger context consumes additional memory and may force mixed execution or fail. Measure your own latency and memory use instead of borrowing a throughput figure from another GPU.

If sharing the GPU with media transcoding, test an actual transcode and chat together while watching latency and VRAM. If media performance regresses, stop Ollama with `docker compose stop ollama` and reduce workload or move inference. Container CPU/RAM limits do not reserve video-engine or VRAM capacity. To revert to CPU, remove the `COMPOSE_FILE` line and recreate Ollama with `docker compose up -d --force-recreate ollama`.

## Back up stopped state and rehearse recovery

The default WebUI database and uploads live together in `data/webui`. Copying the live SQLite file alone can miss consistent database state or its associated files. This small deployment uses a short maintenance window and archives **the whole project**, including both data directories, `.env`, selected image digests, and any GPU override. Model files make it larger, but preserve the downloaded artifact instead of depending on an unchanged registry tag.

Create a saved browser conversation before the backup, then run:

```bash
cd /opt/gntech/local-ai
install -d -m 0700 /srv/backups/local-ai
docker compose exec -T ollama ollama list > model-inventory.txt
archive="/srv/backups/local-ai/local-ai-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
(
  set -e
  umask 077
  docker compose stop -t 60
  trap 'docker compose start' EXIT
  tar -czf "$archive" -C /opt/gntech/local-ai .
  sha256sum "$archive" > "$archive.sha256"
)
```

If stop or archive creation fails, the command must be investigated; do not count a partial file as a backup. The exit trap attempts to restart services even when archiving fails. Verify `docker compose ps` and browser chat afterward. Transfer the archive **and checksum** to encrypted off-host backup storage with access independent of this server. The archive contains passwords' database records, chats, documents, and the session secret; a checksum detects corruption, not malicious replacement or disclosure.

For a restore drill, use an empty sibling directory and CPU mode, so the rehearsal does not compete for the production GPU. In the commands below, set `archive` to the actual completed backup file. This copies confidential state; keep the rehearsal private and remove it after review.

```bash
archive=/srv/backups/local-ai/REPLACE_WITH_YOUR_BACKUP.tar.gz
sha256sum -c "$archive.sha256"
# Run only if checksum verification succeeded.
test ! -e /opt/gntech/local-ai-restore || { echo 'Restore directory exists'; exit 1; }
install -d -m 0700 /opt/gntech/local-ai-restore
tar -xzf "$archive" -C /opt/gntech/local-ai-restore
cd /opt/gntech/local-ai-restore
sed -i '/^COMPOSE_FILE=/d; s/^WEBUI_PORT=.*/WEBUI_PORT=3001/' .env
docker compose -p ai-restore config --quiet
docker compose -p ai-restore up -d
curl --fail --silent --show-error http://127.0.0.1:3001/health
docker compose -p ai-restore exec ollama ollama list
```

Use a second workstation tunnel, `ssh -N -L 3001:127.0.0.1:3001 ops@ai-server.example.net`, and open `http://127.0.0.1:3001`. Sign in with the backed-up account, open the saved conversation, and complete a new chat using the restored model. A health response or a listed tar archive does not establish recovery. The second CPU instance needs its own RAM/disk allowance; rehearse on another server if the production host lacks headroom.

Stop the rehearsal after recording the result:

```bash
cd /opt/gntech/local-ai-restore
docker compose -p ai-restore down
```

`down` does not delete the bind-mounted data. Retain or securely remove the confidential rehearsal copy according to your data policy. For disaster recovery, restore the same archive on a replacement host with Docker installed, retain the original secret and data, and repeat this application-level check before allowing access.

## Update with a recovery point

Read both upstream release notes before changing `.env`. Open WebUI 0.13.5 includes a chat-history database migration; an older container must not simply be started against the migrated database. Take the stopped backup above, test the new versions on a restore copy, then change production's two image references deliberately and pull them:

```bash
cd /opt/gntech/local-ai
# Edit OLLAMA_IMAGE and WEBUI_IMAGE in .env to reviewed release references.
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose logs --tail=100 ollama open-webui
```

Resolve new release tags to their corresponding digests before treating the change as pinned. Repeat browser login, a completed response, saved history, and recreation checks. On failure, stop the new containers, preserve the failed state for diagnosis, and restore the pre-upgrade archive into a fresh directory with its old image references. Verify it privately before switching back. A container-only downgrade cannot undo a database migration.

## Diagnose the layer that failed

| Symptom | Check and interpretation |
|---|---|
| Workstation page unavailable | Check the SSH process, forwarding errors, and server-side `curl` to port 3000. A closed tunnel is independent of a working backend. |
| WebUI starts but has no models | Run `ollama list`, then the in-container API probe. Check the saved Ollama URL in WebUI; downloading a model does not refresh every browser automatically. |
| Pull fails | Review Ollama logs, DNS, registry reachability, and `df -h`. A failed download is not evidence of insufficient GPU memory. |
| Process exits or restarts | Inspect `docker inspect "$(docker compose ps -aq ollama)" --format '{{.State.OOMKilled}}'` and service logs. The 8 GiB container RAM ceiling is separate from available VRAM. |
| GPU request fails or uses CPU | Check host `nvidia-smi`, the active Compose files, device reservation, and Ollama logs. Recreate the container after correcting runtime configuration; do not add privileged mode. |
| Login/history disappears after recreation | Check the effective bind-mount paths and original `.env`. A different working directory/project or a new empty data mount may look like a fresh installation. Do not create another admin over missing state before investigating. |
| Environment edit has no visible effect | Inspect the corresponding saved admin setting. Do not assume that container recreation overwrites database configuration. |

Keep the initial service small: one local model, no remote providers, no executable tools, and SSH access. Add document retrieval, SSO, or a public HTTPS gateway only as separate integrations with their own authorization and data-flow checks. A successful local chat is a useful foundation; it does not validate those additional paths.

## Official references

- [Ollama 0.40.19 release](https://github.com/ollama/ollama/releases/tag/v0.40.19), [versioned environment configuration](https://github.com/ollama/ollama/blob/v0.40.19/envconfig/config.go), [Docker deployment](https://docs.ollama.com/docker), and [local FAQ](https://docs.ollama.com/faq).
- [Open WebUI 0.13.5 release and migration notes](https://github.com/open-webui/open-webui/releases/tag/v0.13.5), [versioned configuration](https://github.com/open-webui/open-webui/blob/v0.13.5/backend/open_webui/config.py), and [update/data guidance](https://docs.openwebui.com/getting-started/updating/).
- [Docker port publishing and localhost caveat](https://docs.docker.com/engine/network/port-publishing/).
