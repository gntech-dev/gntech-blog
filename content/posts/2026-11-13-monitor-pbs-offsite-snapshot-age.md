---
title: Monitor Off-Site PBS Freshness and the Last Verified Restore
description: Install a scoped PBS inventory collector with a systemd timer, alert separately on missing or stale
  backups, and track verified restore evidence.
date: 2026-11-13 00:00:00-04:00
draft: false
ShowToc: true
tags:
- proxmox
- backup
- monitoring
- disaster-recovery
keywords:
- PBS off-site snapshot age
- Proxmox Backup monitoring
- node exporter textfile
summary: Install a scoped PBS inventory collector with a systemd timer, alert separately on missing or stale backups,
  and track verified restore evidence.
cover:
  image: /images/posts/pbs-offsite-snapshot-age/featured.webp
  alt: An analog clock beside a backup appliance on a warmly lit workbench.
  caption: AI-generated editorial artwork.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

A sync task can succeed while a particular guest has no recent off-site backup. Monitor the destination's inventory directly and keep its result separate from the date of your last successful restore. Together these answer two different questions: how recent is the recoverable data, and when did an operator last prove the recovery path?

This guide extends an existing PBS 4.2 recovery datastore and a Prometheus/Node Exporter monitoring setup. Use a Debian/Ubuntu monitoring host with systemd, Python 3 and the supported `proxmox-backup-client`. The collector checks one exact group; use distinct service/configuration/metric identities if expanding to more groups. Do not point several probes at the same output file.

**Preparation:** the companion collector's parsing/output paths are tested with local fixtures. A real PBS query, systemd deployment, Prometheus scrape and restore still need integration validation. No off-site recovery is claimed by the fixture tests.

## Give inventory access, not restore access

At the **destination** PBS, create a local `monitor@pbs` user and a privilege-separated `inventory` API token. Grant both parent and token `DatastoreAudit` on the exact destination namespace. This allows inventory inspection without granting restore or prune authority. Keep the actual restore operator separate with its own scoped read role and independent encryption-key custody.

Record the repository, namespace, expected group and trusted CA/fingerprint. The sample expects `vm/101` in namespace `from-primary`, datastore `offsite`. Confirm the token can list that exact group's snapshots. A permission error must remain a query failure; it must not be converted into an empty-but-successful inventory.

## Install the companion collector and private configuration

Download the complete [collector and test files from this tutorial's PR](https://github.com/gntech-dev/gntech-blog/tree/gntech/pbs-offsite-snapshot-age/examples/pbs-monitoring) to a review workspace, or use the matching files from a trusted repository checkout. Review them before installing. The collector uses a bounded subprocess timeout, validates inventory JSON and replaces one metric file atomically. It writes explicit failure status when querying fails instead of preserving a misleading healthy result.

As root on the monitoring host:

```bash
useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin pbs-monitor
install -d -o root -g root -m 0755 /opt/gntech/pbs-monitoring
install -d -o root -g pbs-monitor -m 0750 /etc/pbs-monitoring
install -d -o pbs-monitor -g pbs-monitor -m 0755 /var/lib/gntech-pbs-metrics
install -o root -g root -m 0755 pbs-offsite-probe.py /opt/gntech/pbs-monitoring/
```

If the service account already exists, inspect and reuse it instead of rerunning `useradd`. The filename installed here is the supplied companion script, not a custom exporter you need to invent.

Create `/etc/pbs-monitoring/probe.env` with owner root and mode 0600:

```ini
PBS_REPOSITORY=monitor@pbs!inventory@pbs-recovery.example:offsite
PBS_PASSWORD_FILE=/etc/pbs-monitoring/token
PBS_NAMESPACE=from-primary
PBS_EXPECTED_GROUP=vm/101
PBS_TEXTFILE=/var/lib/gntech-pbs-metrics/pbs_offsite.prom
```

Store only the token secret in `/etc/pbs-monitoring/token`, owned by `pbs-monitor`, mode 0600. Enter it through a hidden prompt or approved secret-management process. For self-signed PBS TLS, add the independently verified `PBS_FINGERPRINT` to the environment file; do not learn trust by bypassing certificate validation. Ensure no inherited `PBS_PASSWORD` overrides the intended file.

Run the companion's fixture tests in your checkout with `python3 -m unittest -v test_pbs_offsite_probe.py`. These cover the data contract and failure output, not server access.

## Schedule the query through systemd

Save `/etc/systemd/system/gntech-pbs-inventory.service`:

```ini
[Unit]
Description=Collect one expected off-site PBS backup group
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=pbs-monitor
Group=pbs-monitor
EnvironmentFile=/etc/pbs-monitoring/probe.env
ExecStart=/usr/bin/python3 /opt/gntech/pbs-monitoring/pbs-offsite-probe.py
TimeoutStartSec=90s
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/gntech-pbs-metrics
```

Save `/etc/systemd/system/gntech-pbs-inventory.timer`:

```ini
[Unit]
Description=Refresh off-site PBS inventory every minute

[Timer]
OnBootSec=45s
OnUnitActiveSec=60s
AccuracySec=5s

[Install]
WantedBy=timers.target
```

Then validate and run:

```bash
systemd-analyze verify /etc/systemd/system/gntech-pbs-inventory.service \
  /etc/systemd/system/gntech-pbs-inventory.timer
systemctl daemon-reload
systemctl start gntech-pbs-inventory.service
cat /var/lib/gntech-pbs-metrics/pbs_offsite.prom
systemctl enable --now gntech-pbs-inventory.timer
systemctl list-timers gntech-pbs-inventory.timer
```

The service account owns only this probe's output directory. It cannot rewrite the installed collector or system unit. If a command times out or returns invalid JSON, the service exits unsuccessfully and the metric reports query failure; check its journal through an authorized administrator.

## Expose the metric file through the existing exporter

Configure Node Exporter's textfile collector to read `/var/lib/gntech-pbs-metrics`, preserving its existing listener and other required flags. On Debian's packaged service inspect `/etc/default/prometheus-node-exporter` and the unit before changing `ARGS`; upstream installations may use another unit. If a collector directory is already in use, integrate this probe into the intended existing layout rather than silently discarding other collectors.

Restart the exporter through its service manager, then confirm these samples appear in its `/metrics` response and through the existing Prometheus target:

| Metric | Meaning |
|---|---|
| `gntech_pbs_inventory_query_success` | 1 only when the inventory command and data validation succeeded |
| `gntech_pbs_expected_group_present` | Exact expected group has at least one listed snapshot |
| `gntech_pbs_newest_snapshot_timestamp_seconds` | Newest matching snapshot's UNIX timestamp, 0 when no usable inventory |
| `gntech_pbs_inventory_collected_timestamp_seconds` | When this collector attempt completed |

The collector exposes one fixed group per instance without putting credentials or arbitrary backup IDs into labels. Use the existing `job`/`instance` scrape labels to identify the probe host. Keep exporter access restricted; port reachability alone is not an authentication policy.

## Load separate failure rules

Save `rules/pbs-recovery.yml`, replacing the example scrape labels with the **actual** target that exports these files. This example assumes one dedicated probe target; for several expected probe hosts create explicit inventory checks for each.

```yaml
groups:
  - name: pbs-recovery
    rules:
      - alert: PBSInventoryQueryFailed
        expr: gntech_pbs_inventory_query_success{job="linux",instance="monitor.example.com:9100"} == 0
        for: 2m
        labels: {severity: warning, service: backup-recovery}
        annotations:
          summary: "Cannot query the off-site PBS inventory"
      - alert: PBSExpectedGroupMissing
        expr: |
          (gntech_pbs_expected_group_present{job="linux",instance="monitor.example.com:9100"} == 0)
          and on (job,instance)
          (gntech_pbs_inventory_query_success == 1)
        for: 2m
        labels: {severity: warning, service: backup-recovery}
        annotations:
          summary: "Expected off-site backup group has no snapshots"
      - alert: PBSBackupTooOld
        expr: |
          (time() - gntech_pbs_newest_snapshot_timestamp_seconds{job="linux",instance="monitor.example.com:9100"} > 93600)
          and on (job,instance) (gntech_pbs_expected_group_present == 1)
          and on (job,instance) (gntech_pbs_inventory_query_success == 1)
        for: 5m
        labels: {severity: warning, service: backup-recovery}
        annotations:
          summary: "Off-site backup is older than the selected 26-hour limit"
      - alert: PBSInventoryCollectorStale
        expr: |
          absent(gntech_pbs_inventory_collected_timestamp_seconds{job="linux",instance="monitor.example.com:9100"})
          or (time() - gntech_pbs_inventory_collected_timestamp_seconds{job="linux",instance="monitor.example.com:9100"} > 180)
        for: 2m
        labels: {severity: warning, service: backup-recovery}
        annotations:
          summary: "PBS inventory collector stopped or disappeared"
```

A twenty-six-hour freshness limit is only a sample for a daily backup/sync. Choose the threshold from your recovery-point objective and observed completion times. Validate rules and the complete Prometheus configuration with matching `promtool`, apply through the existing deployment workflow, and confirm the group appears on the Rules page. Route `service=backup-recovery` to a tested contact point.

## Record an actual verified restore separately

Create a small encrypted canary archive with a trusted marker checksum and retain its exact snapshot/key mapping using the recovery-key procedure. Use a separate restore identity and private encrypted scratch directory. Restore that exact archive from the **destination**, verify the marker with `sha256sum -c`, and record success only after the comparison passes.

The companion `record-restore-success.py` writes `gntech_pbs_last_verified_restore_timestamp_seconds` atomically after you supply the trusted checksum file and restored directory. It runs as the authorized restore operator, not the inventory token. The marker must have been recorded before the restore through an independent trusted path. It does not turn a file restore into evidence of a guest boot or application recovery.

Add a rule for that exact exporter target checking `time() - gntech_pbs_last_verified_restore_timestamp_seconds > 2592000` (thirty days), plus an `absent(...)` check for no recorded evidence. Match the cadence to your restore policy. Keep `node_textfile_scrape_error` and the exporter's own scrape health monitored as well.

## Rehearse the distinctions and recover the probe

On a test namespace, temporarily select a nonexistent group: require a successful query with group-present 0 and its matching alarm. Use an invalid test credential: require query-success 0 and a failed service, not an empty inventory success. Stop the timer: require stale/missing collector detection. Temporarily lower the freshness threshold on the test target instead of deleting backups.

Restore the original config, restart the service/timer, and confirm fresh metrics plus delivered recovery notifications. Run the canary restore and confirm only its verified timestamp advances. Never update restore evidence just because a new snapshot or sync task exists.

Back up the installed collector, non-secret settings, protected token recovery process and rules. If a change fails, restore the known-good script/configuration, rerun the service and inspect both the metric contents and Prometheus. Keep the collector account free of prune permissions; this monitoring installation does not need to delete a backup.

## Official references

- [PBS inventory, authentication and encryption](https://pbs.proxmox.com/docs/backup-client.html)
- [Client snapshot and restore commands](https://pbs.proxmox.com/docs/proxmox-backup-client/man1.html)
- [PBS roles and token ACLs](https://pbs.proxmox.com/docs/user-management.html)
- [Node Exporter textfile collector](https://github.com/prometheus/node_exporter#textfile-collector)
- [Prometheus rules and pending periods](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)
