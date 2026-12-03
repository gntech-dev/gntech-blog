---
title: Add Independent Outage Detection to Your Monitoring Server
description: Send a persistent Prometheus watchdog through Alertmanager to an outside observer, then verify alerts
  when your monitoring path stops.
date: 2026-11-11 18:00:00-04:00
draft: false
ShowToc: true
tags:
- prometheus
- alertmanager
- observability
- monitoring
- homelab
keywords:
- Alertmanager watchdog
- Prometheus heartbeat
- Healthchecks.io
- dead man's switch
summary: Send a persistent Prometheus watchdog through Alertmanager to an outside observer, then verify alerts when
  your monitoring path stops.
cover:
  image: /images/posts/external-alertmanager-heartbeat/featured.webp
  alt: A lit communications mast on a distant ridge seen from a dark server room.
  caption: AI-generated editorial artwork.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

If your monitoring VM fails, its normal alert channel fails with it. Add an outside observer that expects regular check-ins and warns you when they stop. The check-in should travel through the same rule evaluator and Alertmanager you depend on, rather than a separate cron job that could stay healthy while alerting is broken.

This guide adds a watchdog to an existing Prometheus/Alertmanager deployment. It uses Healthchecks.io as the independent observer; a self-hosted instance is suitable only when it lives outside the monitored host's power, network and identity dependencies. You need administration of the monitoring configuration and an external notification destination you control.

**Preparation:** configuration is based on the official integration documentation. Provider registration, real check-ins and outside notifications require validation in your environment; no external delivery is claimed here.

## Choose what the observer measures

| Path | What a missing check-in can reveal |
|---|---|
| Constant Prometheus rule | Evaluator or rule-loading failure |
| Alertmanager route and webhook | Routing, suppression or sender failure |
| Outbound DNS/TLS/network | Lost connectivity from the monitoring site |
| External notification integration | The observer's ability to contact you independently |

The heartbeat covers this route, not every ordinary receiver. Keep your email or messaging delivery test as a separate check. Give each independent site its own check; two sites sharing a success URL can hide one another's failure.

## Create the outside check and test its contact

In Healthchecks.io, create a dedicated check with the **Simple** schedule. Start with a one-minute period and a two-minute grace time. Assign an integration such as a separately hosted email inbox. Use the integration's test facility and confirm the message reaches you before connecting Prometheus.

Copy the UUID-form HTTPS success URL from that check. It is a credential: someone who knows it can send false health signals. Do not post it in Git or support screenshots. The example accepts normal Alertmanager JSON without embedding private alert details.

On the monitoring host, save it as `secrets/watchdog-url` inside the private project directory. In the Compose layout from the alert-delivery tutorial, the parent directory is mode 0700. Use a hidden prompt:

```bash
umask 077
read -r -s -p 'Dedicated Healthchecks success URL: ' watchdog_url
printf '\n'
test -n "$watchdog_url"
printf '%s' "$watchdog_url" > secrets/watchdog-url
unset watchdog_url
chmod 644 secrets/watchdog-url
```

Add a read-only file mount to the **existing** Alertmanager service:

```yaml
- ./secrets/watchdog-url:/run/secrets/watchdog-url:ro
```

This is one entry under that service's `volumes`, not a separate Compose document. The mode allows the container user to read the bind-mounted file; protect the host parent and back up secrets separately. For a native systemd service, use an equivalent protected path readable only by the service account and adjust `url_file` below.

## Add a dedicated route and receiver

Save this rule as `rules/watchdog.yml` under a rule path already loaded by Prometheus:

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

In Alertmanager, add this child to the existing root route's `routes` list, **before broad matching routes**:

```yaml
- receiver: external-watchdog
  matchers:
    - 'alertname="MonitoringWatchdog"'
  group_by: [alertname]
  group_wait: 0s
  group_interval: 1m
  repeat_interval: 1m
```

Add its receiver to the existing `receivers` list:

```yaml
- name: external-watchdog
  webhook_configs:
    - url_file: /run/secrets/watchdog-url
      send_resolved: false
```

Do not replace the normal operator receiver. This child does not continue to sibling routes; it keeps a deliberately always-firing alert out of ordinary paging. Review existing inhibition rules and avoid maintenance silences that match this watchdog unintentionally.

`send_resolved: false` matters because the success URL treats a received POST as a check-in; it does not interpret a resolved alert as an outage. The outside observer detects **missing requests**. Its period/grace must exceed the normal repeat spacing plus acceptable delivery jitter. A last accepted ping at 12:00 with these sample settings becomes late near 12:01 and down near 12:03; message transport can add more delay.

## Apply and prove repeated check-ins

Make the rule readable by Prometheus. Validate the complete Prometheus and Alertmanager configurations with the selected images' `promtool` and `amtool`. In the Compose deployment:

```bash
chmod 644 rules/watchdog.yml
docker compose config --quiet
docker compose run --rm --no-deps --entrypoint /bin/promtool \
  prometheus check config /etc/prometheus/prometheus.yml
docker compose run --rm --no-deps --entrypoint /bin/amtool \
  alertmanager check-config /etc/alertmanager/alertmanager.yml
docker compose up -d --force-recreate alertmanager
docker compose restart prometheus
docker compose logs --since 5m alertmanager
```

Recreation applies the new mount; a simple restart would not add it. On the observer's Events page require at least **two distinct accepted check-ins**. A firing watchdog in Prometheus or a 200 HTTP status alone is not equivalent to that record. Check the observed spacing before declaring the period suitable.

## Test loss and recovery in a maintenance window

Use a disposable monitoring deployment first. On an operational monitoring server, this test deliberately interrupts all Alertmanager notifications, so choose a window with another way to observe incidents.

1. Record the last accepted ping, then stop only Alertmanager: `docker compose stop alertmanager`.
2. Leave the external check enabled. Wait for Late, then Down. Confirm the outside integration actually sends the warning to your inbox/device.
3. Restart with `docker compose up -d alertmanager`. Confirm a new accepted ping, the check's return to Up, and any configured recovery message.
4. Repeat later for evaluator failure by stopping only Prometheus. The previously sent alert can continue to generate check-ins until its supplied lifetime expires; account for that delay instead of expecting instant detection.

Record observed detection and recovery times. A missed ping is evidence of a broken monitoring path, not proof of which component failed.

| Failure | First diagnostic |
|---|---|
| No watchdog at evaluator | Loaded rule path and rule evaluation errors |
| Firing watchdog, no outside events | Alertmanager alert/route, URL mount, outbound DNS/TLS, receiver logs |
| Observer Down, no warning received | Observer integration assignment and provider delivery history |
| Check stays Up during a site failure | Another sender using the URL, outstanding alert lifetime, or test did not cut the intended path |

Keep the URL and check identity in the recovery record, without exposing the secret. Back up the rule/configuration and maintain access to the external account independently of your own SSO. When retiring the monitor, pause the outside check before removing the sender so it does not create an abandoned alarm.

## Official references

- [Healthchecks Prometheus integration](https://healthchecks.io/docs/configuring_prometheus/)
- [Check period and grace](https://healthchecks.io/docs/configuring_checks/)
- [Ping acceptance and payload behavior](https://healthchecks.io/docs/http_api/)
- [External notification integrations](https://healthchecks.io/docs/configuring_notifications/)
- [Prometheus alerting rules](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)
- [Alertmanager routing and webhooks](https://prometheus.io/docs/alerting/latest/configuration/)
