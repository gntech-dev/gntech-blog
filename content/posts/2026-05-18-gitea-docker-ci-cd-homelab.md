---
title: Deploy Gitea with Docker Compose and Recover from PostgreSQL Outages
description: Use Docker Compose health checks, a scoped database login and persistent volumes, then verify Git data
  after a database outage and container replacement.
date: '2026-05-18T17:00:00-04:00'
draft: false
ShowToc: true
tags:
- docker
- postgresql
- disaster-recovery
- homelab
keywords:
- Gitea Docker Compose
- Gitea PostgreSQL deployment
- PostgreSQL outage recovery
- self-hosted Git backup
summary: Use Docker Compose health checks, a scoped database login and persistent volumes, then verify Git data
  after a database outage and container replacement.
cover:
  image: /images/posts/late-database-recovery/featured.webp
  alt: An operator reaches toward a standby computer beside another computer on a lit workbench.
  caption: AI-generated editorial artwork.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

Compose can wait for PostgreSQL before starting an application, but that does not answer what happens when the database disappears later. This tutorial deploys a real private Gitea instance and tests both startup ordering and recovery after a PostgreSQL interruption. The final check reads a real repository, not a custom readiness app.

Use a fresh Linux VM with Docker Engine, Compose v2, Bash, OpenSSL, Git and SSH. Allow space for repositories and database backups. This is a private single-host installation: HTTP binds to loopback and Git access uses an SSH-forwarded HTTP connection. It does not publish an internet-facing service or enable Gitea's SSH server.

Choose a reviewed maintained **rootful Gitea image** from the official registry. This example deliberately uses the PostgreSQL 17 data-directory layout; use the supported `postgres:17` branch and record the exact digest. A major-version change needs a database upgrade plan, not simply another image tag. Gitea's rootful and rootless images have different layouts; do not swap them into the same mounts.

**Preparation:** Compose and upstream Gitea/PostgreSQL documentation were reviewed. This deployment and database-recovery drill have not been run here; keep the PR in draft until the selected images pass the acceptance steps.

This revision replaces the existing Gitea guide at its established URL. It concentrates on a complete private deployment and recovery boundary. Public proxying and CI runners should be separate, deliberately scoped changes rather than unverified extras in the same recipe.

## Keep application identity separate from database administration

The database initializes with an administrator password, then creates a separate `gitea` role that owns only the application's database. Gitea receives the application password, not the database administrator password. No PostgreSQL port is published on the host.

Create a new directory:

```bash
umask 077
mkdir -m 0700 gitea-private
cd gitea-private
read -r -p 'Reviewed rootful Gitea image, with tag or digest: ' gitea_image
test -n "$gitea_image"
printf 'GITEA_IMAGE=%s\nPOSTGRES_IMAGE=postgres:17\n' "$gitea_image" > .env
printf 'DB_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 32)" >> .env
printf 'GITEA_DB_PASSWORD=%s\n' "$(openssl rand -hex 32)" >> .env
chmod 600 .env
```

Treat `.env` as a secret and keep it out of Git. Environment credentials remain visible to Docker administrators; they are not isolated from control of the daemon.

Save as `db-init.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail
psql --username "$POSTGRES_USER" --dbname postgres \
  --set=ON_ERROR_STOP=1 --set=app_password="$GITEA_DB_PASSWORD" <<'SQL'
CREATE ROLE gitea LOGIN PASSWORD :'app_password';
CREATE DATABASE gitea OWNER gitea;
SQL
```

The official PostgreSQL entrypoint runs this only for an **empty** database volume. Changing `.env` later does not rotate an already-created database role password. Rotate through SQL and update the application together.

## Define the Compose service

Save as `compose.yaml`:

```yaml
name: gitea-private
services:
  db:
    image: ${POSTGRES_IMAGE:?Select PostgreSQL 17}
    restart: unless-stopped
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${DB_ADMIN_PASSWORD:?Set admin password}
      GITEA_DB_PASSWORD: ${GITEA_DB_PASSWORD:?Set application password}
    volumes:
      - database:/var/lib/postgresql/data
      - ./db-init.sh:/docker-entrypoint-initdb.d/10-gitea.sh:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d postgres"]
      interval: 5s
      timeout: 3s
      retries: 12
      start_period: 10s
  gitea:
    image: ${GITEA_IMAGE:?Select rootful Gitea}
    restart: unless-stopped
    depends_on:
      db:
        condition: service_healthy
    environment:
      USER_UID: "1000"
      USER_GID: "1000"
      GITEA__database__DB_TYPE: postgres
      GITEA__database__HOST: db:5432
      GITEA__database__NAME: gitea
      GITEA__database__USER: gitea
      GITEA__database__PASSWD: ${GITEA_DB_PASSWORD:?Set application password}
      GITEA__server__ROOT_URL: http://localhost:3000/
      GITEA__server__DISABLE_SSH: "true"
      GITEA__service__DISABLE_REGISTRATION: "true"
    ports:
      - "127.0.0.1:3000:3000"
    volumes:
      - gitea-data:/data
volumes:
  database:
  gitea-data:
```

`db:5432` is a Compose DNS name inside the project, not the host's loopback. Health checking gates initial startup; it does not recreate schema, validate every query, or restart Gitea whenever PostgreSQL becomes unhealthy. The two named volumes persist across ordinary container replacement.

```bash
chmod 755 db-init.sh
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose ps
docker compose logs --since 5m db gitea
```

Do not print full expanded Compose configuration into shared logs because it includes passwords. Inspect the pulled image references/digests with `docker compose images` and `docker image inspect` and record them privately with the deployment configuration.

## Complete private setup and create real test data

From your laptop:

```bash
ssh -N -L 3000:127.0.0.1:3000 ops@gitea-host.example.com
```

Open `http://localhost:3000`. Confirm the installation page's database fields point to `db:5432`, database `gitea`, and the dedicated `gitea` role. Complete setup and create the initial administrator through the private browser connection. Keep registration disabled, configure MFA and save independent recovery access. Verify the installer cannot be reused after setup.

Create a private `recovery-check` repository with a README and a known test file. Clone it using the exact HTTP URL shown by Gitea, add a harmless commit, and record its ID with `git rev-parse HEAD`. Use a scoped application token or an approved credential helper when required; do not include passwords in clone URLs or shell history.

On the host, verify the application role is not a database superuser:

```bash
docker compose exec -T db psql -U postgres -d postgres \
  -c "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname='gitea';"
```

All three privilege flags should be false. The database owner can still manage its own schema, which Gitea needs for migrations. Keep other applications in separate databases and roles.

## Test the initial database gate

Perform this only on the new disposable instance after saving the test data. Stop both services without deleting volumes:

```bash
docker compose stop gitea db
docker compose up -d gitea
docker compose ps
```

Compose should start the dependency, wait for its health condition, then start Gitea. Verify the repository and recorded commit through the browser or a fresh clone. If PostgreSQL never becomes healthy, inspect its logs and storage; do not bypass the condition and call the deployment healthy.

## Test an outage after the application is running

Record the running application container before the interruption:

```bash
gitea_id="$(docker compose ps -q gitea)"
docker inspect --format '{{.Id}} {{.State.StartedAt}} {{.RestartCount}}' "$gitea_id"
docker compose stop db
```

Use a new browser request that needs the database, such as opening the private repository while authenticated. Record the error and Gitea logs. Static pages or cached assets are not a valid outage probe. Restore PostgreSQL with `docker compose up -d db`, wait for its healthy state, then retry the real repository operation.

Compare the Gitea container ID, start time and restart count afterward. If the operation succeeds without an application restart, that establishes runtime recovery for these selected versions and this case. If it does not, preserve the error, check connection/authentication state and use `docker compose restart gitea` as an explicit recovery action. Do not describe an operator restart as automatic reconnection.

Next, in the same disposable project, replace only the database container while retaining its named volume:

```bash
docker compose up -d --no-deps --force-recreate db
docker compose ps
```

Repeat the authenticated repository check and fresh clone. This tests container replacement using the same PostgreSQL major and existing data, not disaster recovery or a major database upgrade. An existing TCP connection cannot move to another container; the application must establish a new one after it fails.

## Back up both parts before upgrades

The service consists of repositories/files in `gitea-data`, the PostgreSQL database, and configuration/secrets. A database dump alone is incomplete. To create a consistent maintenance-window backup, stop Gitea writes, use the database's native dump tooling, and preserve the matching Gitea data/configuration through your backup system. Follow the official restore procedure on a separate host and verify the recorded repository, not just an archive listing.

Keep the previous images and a compatible backup before upgrading. A schema migration can make image-only rollback unsafe. Do not use `docker compose down --volumes` as routine troubleshooting; that removes the data this deployment is intended to preserve.

| Symptom | Investigate |
|---|---|
| Database health never passes | DB logs, disk space, volume permissions and initialization failure |
| Gitea cannot authenticate | Application role, actual stored password and configuration; `.env` edits do not rewrite old DB credentials |
| Setup wizard reappears | Gitea data/config volume attachment and intended project identity |
| Repository missing after replacement | Same named volumes, correct project name, correct database and repository path |
| App stays broken after database returns | Application logs and observed reconnection behavior; record any required restart |

Before public use, add a deliberately configured HTTPS proxy, correct external ROOT_URL, access controls, notifications, monitoring and tested backups. This private deployment is a complete starting point for the database workflow; internet exposure is a separate change.

## Official references

- [Gitea rootful Docker installation](https://docs.gitea.com/installation/install-with-docker/)
- [Gitea database compatibility and preparation](https://docs.gitea.com/installation/database-prep/)
- [Gitea environment configuration](https://docs.gitea.com/administration/config-cheat-sheet/)
- [Gitea backup consistency](https://docs.gitea.com/administration/backup-and-restore/)
- [Compose health-based dependency ordering](https://docs.docker.com/compose/how-tos/startup-order/)
- [Official PostgreSQL image initialization](https://hub.docker.com/_/postgres/)
