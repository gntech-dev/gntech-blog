---
title: Deploy Reliable Prometheus Alerts with Independent Outage Detection
description: Configure persistent Prometheus and Alertmanager services, deliver firing and recovery emails, and
  troubleshoot routing and maintenance changes.
date: 2026-11-11 00:00:00-04:00
draft: false
ShowToc: true
tags:
- prometheus
- alertmanager
- observability
- troubleshooting
- homelab
keywords:
- Alertmanager webhook test
- Alertmanager API v2
- missing notification
- alert routing
summary: Configure persistent Prometheus and Alertmanager services, deliver firing and recovery emails, and troubleshoot
  routing and maintenance changes.
cover:
  image: /images/posts/alertmanager-notification-test/featured.webp
  alt: Amber indicator on a dark operations bench beside a compact network rack.
  caption: AI-generated editorial artwork.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

A green monitoring dashboard is little help when nobody receives the outage warning. This guide connects Prometheus rules to Alertmanager and an SMTP mailbox, then verifies the complete path with one temporary rule. It also gives you a usable configuration-change and maintenance workflow.

Use a dedicated Linux monitoring VM with Docker Engine and the Compose plugin, Bash, curl and SSH. You need an SMTP account permitted to send application notifications over STARTTLS, its server/port and an inbox you control. This example uses port 587 and password authentication; an account requiring OAuth instead needs a compatible receiver or relay. Do not assume Microsoft 365 permits SMTP password authentication for your tenant.

The web interfaces bind only to loopback. Access them through SSH; production target collection needs an approved private or authenticated network path. There is no public metrics or administration endpoint in this setup.

**Preparation:** official configuration references were reviewed for this revision. The deployment and external SMTP delivery remain to be exercised on the selected images. A successful build does not establish email delivery.

## Understand the two services

| Component | Responsibility | Persistent data |
|---|---|---|
| Prometheus | Scrape targets and evaluate rules | Time-series database |
| Alertmanager | Group, route, silence and deliver notifications | Silences and notification history |
| SMTP service | Accept and transport email | Provider-specific delivery records |

Prometheus sends alerts to the **Compose service name** `alertmanager:9093`. A browser on your laptop uses an SSH-forwarded localhost port. Neither address is a public hostname. A firing Prometheus rule, an Alertmanager alert and a received message are three different checkpoints.

## Create a persistent deployment

Use a new directory so these commands cannot replace an existing monitoring configuration. In a Bash shell with permission to administer Docker:

```bash
umask 077
mkdir -m 0700 monitoring-alerts
cd monitoring-alerts
mkdir rules secrets
read -r -p 'Reviewed Prometheus image, including release tag or digest: ' prometheus_image
read -r -p 'Reviewed Alertmanager image, including release tag or digest: ' alertmanager_image
test -n "$prometheus_image" && test -n "$alertmanager_image"
printf 'PROMETHEUS_IMAGE=%s\nALERTMANAGER_IMAGE=%s\n' \
  "$prometheus_image" "$alertmanager_image" > .env
read -r -s -p 'SMTP application password: ' smtp_password
printf '\n'
printf '%s' "$smtp_password" > secrets/smtp-password
unset smtp_password
chmod 755 rules
chmod 644 secrets/smtp-password
```

Choose maintained releases from the official Prometheus and Alertmanager release pages; use `prom/prometheus` and `prom/alertmanager` images for the respective fields. Record the exact digests after pulling. Selecting releases is a deliberate deployment input, not a reason to use an unreviewed `latest` tag.

The password file is readable inside the container. Its parent project directory remains mode 0700 on the host. Docker administrators can still read mounted secrets. Do not put this directory into a public repository or print expanded configuration in support logs.

Save as `compose.yaml`:

```yaml
name: monitoring-alerts
services:
  prometheus:
    image: ${PROMETHEUS_IMAGE:?Select a reviewed image}
    restart: unless-stopped
    ports: ["127.0.0.1:9090:9090"]
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - ./rules:/etc/prometheus/rules:ro
      - prometheus-data:/prometheus
    command:
      - --config.file=/etc/prometheus/prometheus.yml
      - --storage.tsdb.path=/prometheus
      - --storage.tsdb.retention.time=15d
  alertmanager:
    image: ${ALERTMANAGER_IMAGE:?Select a reviewed image}
    restart: unless-stopped
    ports: ["127.0.0.1:9093:9093"]
    volumes:
      - ./alertmanager.yml:/etc/alertmanager/alertmanager.yml:ro
      - ./secrets/smtp-password:/run/secrets/smtp-password:ro
      - alertmanager-data:/alertmanager
    command:
      - --config.file=/etc/alertmanager/alertmanager.yml
      - --storage.path=/alertmanager
      - --cluster.listen-address=
volumes:
  prometheus-data:
  alertmanager-data:
```

Save as `prometheus.yml`:

```yaml
global:
  scrape_interval: 30s
  evaluation_interval: 30s
  external_labels:
    site: lab
rule_files:
  - /etc/prometheus/rules/*.yml
alerting:
  alertmanagers:
    - static_configs:
        - targets: ["alertmanager:9093"]
scrape_configs:
  - job_name: prometheus
    static_configs:
      - targets: ["localhost:9090"]
```

Save as `alertmanager.yml`, replacing **all four** email/server examples with values for your account:

```yaml
global:
  smtp_smarthost: smtp.example.com:587
  smtp_from: monitoring@example.com
  smtp_auth_username: monitoring@example.com
  smtp_auth_password_file: /run/secrets/smtp-password
  smtp_require_tls: true
route:
  receiver: operators
  group_by: [site, alertname, instance]
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 4h
receivers:
  - name: operators
    email_configs:
      - to: your-inbox@example.com
        send_resolved: true
```

Keep the initial routing tree small. `group_wait` delays the first notification so related events can arrive; `group_interval` controls opportunities for updates to an existing group; `repeat_interval` controls reminders. A five-minute group interval can delay a recovery message. `resolve_timeout` is not the normal tuning control for Prometheus alerts, which carry end times.

## Validate configuration before starting

Make only the mounted configuration files readable, then validate with the binaries from the selected images:

```bash
chmod 644 prometheus.yml alertmanager.yml
docker compose config --quiet
docker compose pull
docker compose run --rm --no-deps --entrypoint /bin/promtool \
  prometheus check config /etc/prometheus/prometheus.yml
docker compose run --rm --no-deps --entrypoint /bin/amtool \
  alertmanager check-config /etc/alertmanager/alertmanager.yml
docker compose up -d
docker compose ps
curl --fail http://127.0.0.1:9090/-/ready
curl --fail http://127.0.0.1:9093/-/ready
```

Readiness is the beginning of verification. Record the image IDs/digests with `docker compose images` and `docker image inspect` for your selected image references. Validate again whenever you change a release.

On your laptop, open a separate SSH session, replacing the login and host:

```bash
ssh -N -L 19090:127.0.0.1:9090 -L 19093:127.0.0.1:9093 ops@monitor.example.com
```

Open `http://127.0.0.1:19090` and `http://127.0.0.1:19093`. Keep the SSH session running. Public URLs in notification links need a separately secured external URL configuration; the local defaults here are for administration through the tunnel.

## Verify a firing message and its recovery

Save a temporary `rules/delivery-test.yml`:

```yaml
groups:
  - name: delivery-test
    rules:
      - alert: TutorialDelivery
        expr: vector(1)
        for: 1m
        labels:
          severity: warning
          service: monitoring-test
        annotations:
          summary: "Planned notification delivery test"
          description: "Confirm receipt, then disable the temporary rule to test recovery."
```

Set its mode to 0644, rerun the Prometheus configuration check, and restart only Prometheus with `docker compose restart prometheus`. In the UI, observe pending then firing. Confirm Alertmanager sees `TutorialDelivery`. Finally, record the actual message in your mailbox, including its arrival time.

After the firing email arrives, change only the expression to `vector(0) > 1`, validate, and restart Prometheus again. This produces no alert samples and lets the same rule resolve. Wait through evaluation and group processing, then confirm the **resolved email**. Do not create a silence for this part of the test: silence suppresses delivery rather than proving recovery.

Once both messages are recorded, remove only the temporary rule file and validate/restart again. Add real target jobs and rules to this directory. For a Linux exporter, `up{job="linux"} == 0` detects configured targets that cannot be scraped; inventory checks are also needed when a target is removed entirely. Keep changing values such as error text in annotations, not identity labels.

## Maintain the service without losing state

Create maintenance silences from Alertmanager's UI with exact `site`, `instance` and relevant alert matchers, a short expiry, an owner and a reason. Preview matching alerts. A silence for one host must not hide a peer's outage. On expiry, check both the actual service and notification eligibility; expiry does not repair a fault.

Preserve both named volumes across container replacements. A clean Alertmanager restart with empty storage is not the same as preserving silence and notification state. Before an update, back up configuration, secrets through your protected process, and application-consistent persistent state. Record current images and verify a restore separately.

For a routing change, copy the known-good file before editing, validate the candidate with matching `amtool`, then restart only Alertmanager. Confirm readiness **and a delivered test**. If it fails, restore the known-good file, validate and restart again. A valid file can still route to the wrong receiver; `amtool config routes test --config.file=... --verify.receivers=operators severity=warning site=lab` is a useful policy check, not proof of SMTP delivery.

| Symptom | Investigate |
|---|---|
| Rule never becomes firing | Expression result, `for`, evaluation errors and loaded rule files |
| Rule fires; Alertmanager has no alert | Service name, network, alertmanager target and Prometheus logs |
| Alertmanager sees alert; no email | Silences, inhibition, receiver match, SMTP auth/TLS and delivery logs |
| Email arrives late | Pending duration, grouping/repeat settings, receiver errors and retries |
| Recovery absent | Rule actually resolved, same labels, `send_resolved`, group processing and provider delivery |

Use `docker compose logs --since 10m prometheus alertmanager` and the SMTP provider's delivery records. Redact addresses and credentials before sharing. HTML templates should escape annotation data; a useful basic message is better than an elaborate untested template.

Before relying on the service, test a real target outage. The independent watchdog below checks the monitoring path itself.

## Detect failure of the monitoring system itself

Your normal alerting host cannot reliably report its own power or network failure. Add one outside observer for the complete evaluator → Alertmanager → outbound HTTPS path. Use Healthchecks.io or an independently hosted equivalent outside that failure domain. Keep its notification channel independent of your own monitoring server.

In Healthchecks.io, create one dedicated check per site, choose a Simple one-minute period with a two-minute grace, and assign an external integration you can read. Test that integration first. Keep its UUID-form success URL secret. Two sites sharing a check can mask one another's outages.

In the same private Compose directory, store the URL:

```bash
read -r -s -p 'Dedicated external check success URL: ' watchdog_url
printf '\n'
test -n "$watchdog_url"
printf '%s' "$watchdog_url" > secrets/watchdog-url
unset watchdog_url
chmod 644 secrets/watchdog-url
```

The project parent remains mode 0700; the mode makes the bind-mounted file readable to the container. Add `./secrets/watchdog-url:/run/secrets/watchdog-url:ro` to the existing Alertmanager service's volumes. Add `rules/watchdog.yml`:

```yaml
groups:
  - name: monitoring-watchdog
    rules:
      - alert: MonitoringWatchdog
        expr: vector(1)
        labels:
          severity: none
          service: monitoring-watchdog
        annotations:
          summary: "Continuous monitoring-path heartbeat"
```

Add a `routes` list under the existing Alertmanager root `route` and put this child before any broad matching route. Keep the normal root receiver:

```yaml
routes:
  - receiver: external-watchdog
    matchers:
      - 'alertname="MonitoringWatchdog"'
    group_by: [alertname]
    group_wait: 0s
    group_interval: 1m
    repeat_interval: 1m
```

Add this receiver under the existing `receivers` list:

```yaml
- name: external-watchdog
  webhook_configs:
    - url_file: /run/secrets/watchdog-url
      send_resolved: false
```

The dedicated route keeps a deliberately always-firing signal out of ordinary paging. A POST to the success URL counts as a check-in, so resolved notifications are disabled. The outside observer alarms on **absence of check-ins**, not on the JSON alert status. Do not mute this route with a broad maintenance silence unintentionally.

Make the rule mode 0644, run the same complete Prometheus/amtool validations, then recreate Alertmanager to apply the new mount and restart Prometheus. A restart alone does not add a new mount. Require two distinct accepted check-ins on the observer's Events page, not merely a firing alert or HTTP success code.

During a planned staging drill, stop only Alertmanager with `docker compose stop alertmanager`. Leave the outside check enabled. Record the last accepted ping, the Down transition and the warning actually received through the independent channel. Restart with `docker compose up -d alertmanager`; require a new accepted ping and recovery. The sample period plus grace implies roughly three minutes before Down, followed by notification transport time. Record actual timing rather than treating that estimate as a delivery guarantee.

Test evaluator loss separately. An alert already sent to Alertmanager can remain alive until its supplied end time, so stopping Prometheus need not stop all check-ins instantly. That expiry and notification processing belong in the observed detection window. A failed outside check cannot by itself distinguish evaluator failure, routing mistakes, lost DNS/TLS or a dead host.

Keep the observer account and its recovery access independent of your primary SSO. If retiring the sender, pause the outside check first. Complete both ordinary firing/recovery email and outside-loss testing before relying on this monitoring path.

## Official references

- [Prometheus configuration and rule files](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)
- [Alert rule lifecycle and labels](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)
- [Alertmanager routing, SMTP, timing and inhibition](https://prometheus.io/docs/alerting/latest/configuration/)
- [Alertmanager management interfaces](https://prometheus.io/docs/alerting/latest/management_api/)
- [Compose service and volume configuration](https://docs.docker.com/reference/compose-file/services/)
- [Prometheus releases](https://github.com/prometheus/prometheus/releases) and [Alertmanager releases](https://github.com/prometheus/alertmanager/releases)

- [Independent observer integration](https://healthchecks.io/docs/configuring_prometheus/)
- [Observer period and grace](https://healthchecks.io/docs/configuring_checks/)
