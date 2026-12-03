# PBS monitoring companion files

Use these files with the off-site PBS monitoring tutorial. Python 3.11+ is required.

Run fixture checks from this directory:

```bash
python3 -m unittest -v test_pbs_offsite_probe.py
```

`pbs-offsite-probe.py` reads the PBS_* environment documented in the tutorial.
It calls the installed PBS client; it does not contain a password or use restore
privileges. A failed query writes query_success=0 and exits 1. The collector
timestamp records an attempt, so query failure and a stopped timer remain separate.

For restore evidence, keep the checksum baseline independent of the restored copy.
First perform a real archive restore using the recovery identity and matching key.
Then run, substituting the actual paths:

```bash
python3 record-restore-success.py \
  --checksum-file /private/recovery/marker.sha256 \
  --restored-directory /private/recovery/restored \
  --metric-file /var/lib/gntech-pbs-metrics/pbs_restore.prom
```

The operator must be allowed to write that metric path. The timestamp advances
only after every baseline file hashes correctly. Empty/mismatching/escaping
baselines fail without updating old evidence. This is file-restore evidence,
not proof of VM boot, application usability or cryptographic audit provenance.
Trust in the probe host and metric writers is still required.

Fixture tests do not prove server compatibility, TLS/ACL correctness, systemd
behavior, exporter scraping or notification delivery. Complete those acceptance
checks in the tutorial before relying on the deployment.
