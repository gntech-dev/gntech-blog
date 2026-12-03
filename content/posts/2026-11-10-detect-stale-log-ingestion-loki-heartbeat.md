---
title: Monitor a Linux Log Pipeline with Alloy, Loki and a Persistent Heartbeat
description: Install a systemd heartbeat, collect it through Alloy, and configure Grafana to warn when the expected
  host stops delivering logs.
date: 2026-11-10 12:00:00-04:00
draft: false
ShowToc: true
tags:
- linux
- logging
- grafana-alloy
- loki
- observability
keywords:
- Loki heartbeat
- LogQL absent_over_time
- Alloy log timestamp
- stale ingestion
summary: Install a systemd heartbeat, collect it through Alloy, and configure Grafana to warn when the expected
  host stops delivering logs.
cover:
  image: /images/posts/loki-log-heartbeat/featured.webp
  alt: Green status light on a small network appliance with blue cables leading toward a server rack.
  caption: AI-generated editorial artwork.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

A quiet application and a broken collector can produce the same empty log view. A heartbeat creates one small event every thirty seconds, giving you an expected signal even when the application has nothing to report. This guide adds a persistent heartbeat to a Linux host and an alert that checks its arrival in Loki.

Use a Debian/Ubuntu host with systemd, Grafana Alloy installed as the `alloy` service, and an existing Loki datasource in Grafana. The [Alloy collection guide](/posts/2026-05-14-grafana-alloy-log-collection/) covers initial collection. You need root on the emitter and permission to create Grafana alert rules/contact points. Use current supported Alloy/Grafana/Loki releases and record `alloy --version` and the server versions with your deployment notes.

The walkthrough assumes Loki is on the same host at `http://127.0.0.1:3100`. A remote Loki requires your established HTTPS/authentication configuration in `loki.write`; do not expose an unauthenticated Loki listener to make this example work.

**Preparation:** official component and alerting references were reviewed. The complete collector-to-contact-point integration remains to be run on the deployment; query examples below describe expected results.

## Define one probe per expected host

The path is **systemd timer → local file → Alloy → Loki → Grafana evaluation → contact point**. Use a stable label such as `host="node-a"`; change the example consistently for each host. Do not use a random label per emitted event. One rule matching several hosts can stay healthy when only one of them is still writing, so begin with one explicitly expected host per rule.

The event carries its producer timestamp. This prevents an old buffered line from looking new solely because it was ingested after an outage. Synchronize the emitter, Loki and Grafana clocks. Monitor the Loki query service and notification route separately: a pipeline heartbeat is only one signal.

## Install the emitter as a service and timer

As root, create a dedicated log location. Confirm the package created the `alloy` group before assigning it:

```bash
getent group alloy
install -d -o root -g alloy -m 0750 /var/log/gntech-heartbeat
touch /var/log/gntech-heartbeat/heartbeat.log
chown root:alloy /var/log/gntech-heartbeat/heartbeat.log
chmod 0640 /var/log/gntech-heartbeat/heartbeat.log
```

Save as `/etc/systemd/system/gntech-log-heartbeat.service`:

```ini
[Unit]
Description=Write an expected log-pipeline heartbeat

[Service]
Type=oneshot
ExecStart=/bin/sh -c '/usr/bin/date --utc --iso-8601=seconds >> /var/log/gntech-heartbeat/heartbeat.log'
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/log/gntech-heartbeat
```

Save as `/etc/systemd/system/gntech-log-heartbeat.timer`:

```ini
[Unit]
Description=Emit a log heartbeat every thirty seconds

[Timer]
OnBootSec=30s
OnUnitActiveSec=30s
AccuracySec=1s
Unit=gntech-log-heartbeat.service

[Install]
WantedBy=timers.target
```

Apply and inspect:

```bash
systemd-analyze verify /etc/systemd/system/gntech-log-heartbeat.service \
  /etc/systemd/system/gntech-log-heartbeat.timer
systemctl daemon-reload
systemctl enable --now gntech-log-heartbeat.timer
systemctl start gntech-log-heartbeat.service
systemctl list-timers gntech-log-heartbeat.timer
tail /var/log/gntech-heartbeat/heartbeat.log
```

Each new line should be an ISO UTC timestamp with an offset. A failed service should be investigated in `journalctl -u gntech-log-heartbeat.service`; it is not evidence that Alloy failed.

## Collect and timestamp the file

Back up `/etc/alloy/config.alloy`, then append these uniquely named components. Preserve the rest of the existing configuration:

```alloy
loki.source.file "gntech_heartbeat" {
  targets = [{
    __path__ = "/var/log/gntech-heartbeat/heartbeat.log",
    job      = "log-heartbeat",
    host     = "node-a",
  }]
  forward_to = [loki.process.gntech_heartbeat.receiver]
}

loki.process "gntech_heartbeat" {
  stage.regex {
    expression = "^(?P<emitted_at>\\S+)$"
  }
  stage.timestamp {
    source            = "emitted_at"
    format            = "RFC3339"
    action_on_failure = "skip"
  }
  forward_to = [loki.write.gntech_heartbeat.receiver]
}

loki.write "gntech_heartbeat" {
  endpoint {
    url = "http://127.0.0.1:3100/loki/api/v1/push"
  }
}
```

If an existing authenticated `loki.write` already handles the correct destination, send the processing component to that receiver and omit the duplicate writer. Keep the heartbeat in the actual collector process whose availability you want to monitor.

Run `alloy validate /etc/alloy/config.alloy`, then `systemctl restart alloy`. Check `systemctl status alloy` and `journalctl -u alloy --since '-5 minutes'`. Confirm that the service user can read the file and traverse its directory. Timestamp parsing failure leaves the existing entry timestamp here; verify the timestamp of an actual event in Loki rather than assuming parsing worked.

Add `/etc/logrotate.d/gntech-heartbeat` so the small file does not grow forever:

```text
/var/log/gntech-heartbeat/heartbeat.log {
    daily
    rotate 7
    missingok
    notifempty
    compress
    delaycompress
    create 0640 root alloy
}
```

Use rename/create rotation and ensure the new file retains those permissions. Test log delivery after your first actual rotation; a working initial file does not establish rotation recovery.

## Verify Loki before configuring the alarm

In Grafana Explore, select the Loki datasource and query:

```logql
{job="log-heartbeat", host="node-a"}
```

Wait for at least two current events. Inspect both label values and event timestamps. Then run an **instant** metric query:

```logql
sum(count_over_time({job="log-heartbeat", host="node-a"}[3m]))
```

A healthy result has a value greater than zero. The count varies with collection timing; do not hard-code six as a pass condition. No series is a different result from a failed query. A fresh event from the wrong host must not make this host's check healthy.

## Create the Grafana rule and real contact point

In Grafana Alerting, create or choose a contact point for an inbox/device you control and send its built-in test notification. Confirm receipt. Create a Grafana-managed rule:

| Setting | Value |
|---|---|
| Query A | The instant count query above, using the correct Loki datasource |
| Reduce B | Last value of A |
| Threshold C | B is below 1 |
| Evaluation | Every 30 seconds |
| Pending period | 1 minute |
| No Data | Alerting |
| Error | Alerting |
| Labels | `service=log-pipeline`, `host=node-a`, `severity=warning` |
| Summary | Expected log heartbeat missing for node-a |

Configure notification routing for these labels to your contact point. If your Grafana version routes `DatasourceNoData` and `DatasourceError` as separate alerts, include and test those routes as well. Enable recovery messages where the integration supports them.

No Data is deliberately an alarm: an empty healthy result must not silently resolve a missing-heartbeat condition. An error is an alarm for observation failure, with a different diagnosis from missing producer events. Keep the test receiver selected until all three states have been observed.

## Test the complete failure and recovery path

Stop **only the emitter timer**, allowing an already-running one-shot service to finish:

```bash
systemctl stop gntech-log-heartbeat.timer
systemctl status gntech-log-heartbeat.service
```

Wait until the last event is outside the three-minute window, plus the pending/evaluation and notification delays. Confirm the count disappears, the rule changes state, and the contact point delivers the warning. Restart with `systemctl start gntech-log-heartbeat.timer` and `systemctl start gntech-log-heartbeat.service`; verify fresh events and the recovery message.

In a separate planned test, stop Alloy while the emitter keeps writing, then restart it. Check that delayed lines retain their producer times and that current events restore health. Do not interrupt a shared production collector just to test the tutorial; use a representative staging host first.

| Observation | Diagnostic |
|---|---|
| File stops changing | Timer, service exit status, disk space and write permissions |
| File advances; Loki remains quiet | Alloy target health, read permissions, timestamp parse and write errors |
| Query returns an error | Loki availability, tenant/authentication and query validity |
| Rule alarms; no notification | Notification policy, mute timings and contact-point delivery history |

Record the host, selected versions, last event time, warning arrival and recovery. Repeat after rotation, collector upgrades or destination changes. To retire the probe, remove/disable its alert first, then disable the timer and remove only the named Alloy components after validating the remaining configuration.

## Official references

- [Alloy Linux service installation](https://grafana.com/docs/alloy/latest/set-up/install/linux/)
- [Alloy file collection](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.file/)
- [Alloy parsing and timestamps](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.process/)
- [Loki metric queries](https://grafana.com/docs/loki/latest/query/metric_queries/)
- [Create Grafana-managed rules](https://grafana.com/docs/grafana/latest/alerting/alerting-rules/create-grafana-managed-rule/)
- [No Data and Error behavior](https://grafana.com/docs/grafana/latest/alerting/fundamentals/alert-rule-evaluation/nodata-and-error-states/)
