---
title: Alert When a Healthy Node Exporter Stops Publishing Required Metrics
description: Distinguish an unreachable exporter, a missing metric and a removed target, then load and test actionable
  Prometheus rules against Node Exporter.
date: 2026-11-22 18:00:00-04:00
draft: false
ShowToc: true
tags:
- prometheus
- monitoring
- alerting
- reliability
keywords:
- missing application metric
- PromQL unless
- exporter up metric missing
- target matching
summary: Distinguish an unreachable exporter, a missing metric and a removed target, then load and test actionable
  Prometheus rules against Node Exporter.
cover:
  image: /images/posts/metric-presence/featured.webp
  alt: Two blue glass spheres and an empty central recess in a wooden tray beside a green beacon and homelab server.
  caption: AI-generated conceptual editorial artwork; not a monitoring dashboard.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

An exporter can answer HTTP successfully while a collector stops exposing a metric your dashboard depends on. A graph with no failures may then mean missing evidence. This guide adds a per-target presence check to an existing Node Exporter job and verifies the difference between missing data and a down target.

Use an existing supported Prometheus deployment scraping at least one Node Exporter, with Alertmanager and a tested notification destination. You need permission to change the Prometheus configuration and one disposable exporter target for the failure tests. The examples use a job named `linux` and the memory collector's `node_memory_MemAvailable_bytes` metric; confirm that this metric is expected on every selected Linux target before applying the rule.

**Preparation:** the expressions and deployment steps were reviewed against official Prometheus/Node Exporter documentation. Live rule evaluation and notification delivery remain deployment acceptance work; no runtime result is claimed here.

## Separate three failure modes

| Observation | Meaning | Needed check |
|---|---|---|
| `up=0` | Configured target was not successfully scraped | Scrape failure rule |
| `up=1`, required series absent | Endpoint responds but expected collector data is missing | Per-target metric presence rule |
| No target series at all | Target removed or discovery/inventory changed | Explicit expected-target inventory |

A zero sample is present data. Presence rules should not reject zero values. Scrape success means the exporter answered; it does not certify every application or collector. Keep the exporter accessible through the existing restricted monitoring path rather than publishing port 9100 to the internet.

In the Prometheus query UI, inspect both:

```promql
up{job="linux"}
```

```promql
node_memory_MemAvailable_bytes{job="linux"}
```

Verify the actual `job` and `instance` labels in your server. Do not copy `instance` labels from an unrelated dashboard. If a target has unusual platform behavior or intentionally disables the collector, exclude it explicitly or use a different expected metric for that target group.

## Save complete operational rules

Save as `rules/linux-metric-health.yml` in a directory already loaded by `rule_files`:

```yaml
groups:
  - name: linux-metric-health
    rules:
      - alert: LinuxExporterDown
        expr: up{job="linux"} == 0
        for: 2m
        labels:
          severity: warning
          service: linux-monitoring
        annotations:
          summary: "Node Exporter cannot be scraped"
          description: "Check the instance label, exporter service and monitoring path."
      - alert: LinuxMemoryMetricMissing
        expr: |
          (up{job="linux"} == 1)
          unless on (job, instance)
          node_memory_MemAvailable_bytes{job="linux"}
        for: 5m
        labels:
          severity: warning
          service: linux-monitoring
        annotations:
          summary: "Expected memory metric is missing from a healthy scrape"
          description: "Inspect the exporter collector configuration and metric relabeling."
```

`unless on (job, instance)` keeps each healthy scrape target only when that same target has no matching metric. Matching on `job` alone would allow one healthy peer to hide another host's missing data. `== 1` filters healthy targets; `== bool 1` instead retains zero-valued elements and is unsuitable for this left-hand set.

The presence check intentionally says nothing when a target has been removed from discovery: without an expected inventory, Prometheus cannot infer which disappeared target was still supposed to exist.

## Add an explicit inventory check for a critical target

For a fixed critical host, add a rule using its **actual scrape instance**, for example:

```yaml
- alert: CriticalLinuxTargetMissing
  expr: absent(up{job="linux", instance="node-a.example.com:9100"})
  for: 5m
  labels:
    severity: warning
    service: linux-monitoring
  annotations:
    summary: "Expected Linux target is absent from monitoring"
    description: "Review discovery and target inventory before treating the host as healthy."
```

This is another entry under the same group's `rules` list. A configured but unreachable host still has `up=0`, so it belongs to the first alert instead. For a dynamic estate, maintain expected inventory in your provisioning/service-discovery system and design the matching contract there; a single broad `absent(up{job="linux"})` only detects loss of the entire job.

## Validate and load the real configuration

Back up the known-good rule and Prometheus configuration. Check that your complete `prometheus.yml` includes a rule-file glob covering this directory. With native binaries:

```bash
promtool check rules rules/linux-metric-health.yml
promtool check config prometheus.yml
```

For the Compose monitoring deployment, use matching binaries from its selected image:

```bash
docker compose run --rm --no-deps --entrypoint /bin/promtool \
  prometheus check config /etc/prometheus/prometheus.yml
docker compose restart prometheus
docker compose logs --since 5m prometheus
```

In Prometheus's Rules page, require the group to appear without evaluation errors. In Alertmanager, confirm that `service=linux-monitoring` follows a route to the intended test receiver. A valid rule file does not prove its labels match your targets or that a person receives the notification.

## Exercise the states on one disposable target

First record healthy queries for the chosen target and a healthy peer. The memory metric should exist, and neither failure rule should be firing after startup settles.

To test the **presence** rule without breaking the exporter, add this entry under the existing `linux` scrape job's `metric_relabel_configs`, substituting the exact test instance:

```yaml
- source_labels: [instance, __name__]
  separator: ";"
  regex: 'node-a\.example\.com:9100;node_memory_MemAvailable_bytes'
  action: drop
```

Merge it with any existing relabel configuration; do not replace other policies. Validate and reload/restart Prometheus. After subsequent scrapes, require `up=1` for the target while that target's memory series is absent. Wait through the five-minute pending period and verify the warning **identifies only that instance**. Confirm its peer remains healthy. Restore the relabel configuration and require fresh memory samples and a resolved notification.

For the **scrape failure** test, stop the disposable Node Exporter service through its normal service manager. Expect `up=0` and `LinuxExporterDown`; the metric-presence rule should not newly fire for a down target. Restart the exporter and verify recovery.

Finally, temporarily remove the disposable fixed target from the scrape configuration to test its explicit inventory rule, then restore it. Do not perform this test on a production target just to generate a screenshot. Record firing/recovery receipts and final target configuration for each case.

## Investigate the cause before changing the expectation

| Missing metric cause | Evidence |
|---|---|
| Collector disabled | Exporter command-line flags/service definition |
| Collector failure | Node Exporter logs and collector success metrics |
| Series dropped by ingestion policy | `metric_relabel_configs` and upstream federation/remote-write policy |
| Renamed/changed metric after upgrade | Selected release notes and raw `/metrics` output |
| Wrong target label | Prometheus Targets page and service-discovery/relabel result |

Use a read-only request to the exporter's `/metrics` from the monitoring host to distinguish exporter output from ingestion filtering. Do not disable the alert simply because a graph is empty. If the expected metric contract changes intentionally, update the rule, dashboards and acceptance tests together.

On failure, restore the previous configuration and rule files, validate, apply through the same deployment path and confirm the expected targets return. Remove the test relabel rule before considering the task complete. Repeat the check after exporter upgrades and discovery changes.

## Official references

- [PromQL set operators and vector matching](https://prometheus.io/docs/prometheus/latest/querying/operators/)
- [Prometheus absent function](https://prometheus.io/docs/prometheus/latest/querying/functions/)
- [Scrape configuration and metric relabeling](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)
- [Rule lifecycle](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)
- [Node Exporter collectors and configuration](https://github.com/prometheus/node_exporter)
