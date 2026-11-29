---
title: "Test Alert Identity When Alertmanager Labels Change"
description: "Compare annotation updates with label changes, observe two fingerprints in one notification group, and resolve each alert identity independently."
date: 2026-11-29T17:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager label identity, alert fingerprint, annotation update, grouped alerts, resolved notifications]
summary: "A loopback-only runtime lab shows why changing a label creates another alert and why one resolved member does not clear the whole notification group."
cover:
  image: "/images/posts/alertmanager-label-identity/featured.webp"
  alt: "Two cream notification cards with distinct amber and red seals stand in one brass tray beside a folded note, with a homelab server and laptop behind them."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

A severity change can look like an update to the same incident. To Alertmanager, changing a label can create another alert identity while the original one remains firing. A shared notification group does not merge those identities into one lifecycle.

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) demonstrates the distinction with a disposable loopback receiver. We update an annotation, change one label, resolve only the new label set, then resolve the original one.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Official Alerts API, Prometheus alerting-rule documentation, current grouping reference, and pinned configuration/API schema reviewed November 29, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed API and webhook assertions for annotation update, label change, mixed recovery, and final recovery. A resolution with the wrong severity label failed while the original critical alert remained firing. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat with your intended deployed release. |
| Not exercised | No production alert, Prometheus rule evaluation, external incident correlation, reload, replica, restart, or annotation-only notification timing guarantee. |

## 1. Separate identity, information, and grouping

The [official Alerts API](https://prometheus.io/docs/alerting/latest/alerts_api/) uses labels to deduplicate alert instances and annotations for additional information. The [Prometheus rule reference](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/) likewise separates rule labels from descriptive annotations.

The fingerprint is useful evidence of identity in this lab. It is not a replacement for reviewing the complete label set, and this guide does not define a permanent cross-version identifier for an external incident database.

| Change in this test | Expected identity effect | What we verify |
|---|---|---|
| Update `annotations.summary` | Same label identity | Updated API summary and unchanged fingerprint. |
| Change `severity` from warning to critical | Another identity | Both label sets remain firing with different fingerprints. |
| Keep `group_by: [alertname, instance]` | Both identities share a group | One webhook `groupKey`, with two members. |
| Resolve critical only | Warning is still firing | Mixed member statuses; top-level group status stays firing. |
| Resolve warning too | No firing identity remains | Final resolved notification. |

The annotation step proves an API state update, **not** immediate delivery of a new notification. Grouping, deduplication, and repeat timing are separate questions. Do not promise that changing a summary will page someone again.

Severity can be a legitimate routing label. The lesson is to account for its lifecycle when it changes. Put constantly changing descriptive measurements in annotations when they do not need to determine identity or routing; do not remove useful routing labels merely to force a single fingerprint.

## 2. Prepare the isolated lab

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Run the blocks in one Bash session. No root access, account, or credentials are needed. Both listeners bind to `127.0.0.1`, and cluster listening is disabled.

Download from the official release and verify the exact archive before extracting it. The checksum checks byte integrity against the release file, not an independent publisher signature.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-label-identity-XXXXXX)"
cd "$lab_dir"
umask 077
version=0.28.1
archive="alertmanager-${version}.linux-amd64.tar.gz"
release="https://github.com/prometheus/alertmanager/releases/download/v${version}"
curl --fail --location --retry 3 "$release/$archive" -o "$archive"
curl --fail --location --retry 3 "$release/sha256sums.txt" -o sha256sums.txt
awk -v file="$archive" '$2 == file {print; found=1} END {if(!found)exit 1}' \
  sha256sums.txt > selected-checksum.txt
sha256sum --check selected-checksum.txt
tar -xzf "$archive" --strip-components=1 \
  "alertmanager-${version}.linux-amd64/amtool" \
  "alertmanager-${version}.linux-amd64/alertmanager"
./alertmanager --version
./amtool --version
```

Retain the version and checksum output. Use an approved current production release and rerun the assertions on it; this fixed historical version only makes the isolated example reproducible.

## 3. Run the identity and recovery drill

The generated configuration has one receiver, so severity cannot change the destination. The group uses `alertname` and `instance`, deliberately excluding severity. This isolates alert identity from routing and group membership.

The script validates that complete configuration, starts its own process, and waits for readiness. It uses a five-minute future `endsAt` so the original warning does not expire naturally during this short test. There is no background resend loop. This is a bounded synthetic API lab, not a production custom alert sender: the official API documentation recommends Prometheus alerting rules for normal operation and describes client resend expectations.

Each resolution preserves the intended label set and original `startsAt`, then supplies a past `endsAt`. API snapshots show which instances still have future end times. The helper intentionally checks `endsAt` rather than treating the API's suppression state as the firing/resolved lifecycle.

```bash
cat > drill.py <<'PYTHON'
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from urllib.request import Request, urlopen

UTC = timezone.utc
evidence = Path("evidence")
evidence.mkdir()
events = []
lock = threading.Lock()

def now():
    return datetime.now(UTC)

def stamp(value):
    return value.isoformat().replace("+00:00", "Z")

class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        event = {"at": stamp(now()), "body": body}
        with lock:
            events.append(event)
            with (evidence / "notifications.jsonl").open("a") as output:
                output.write(json.dumps(event) + "\n")
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass

hook = ThreadingHTTPServer(("127.0.0.1", 0), Hook)
threading.Thread(target=hook.serve_forever, daemon=True).start()
with socket.socket() as reservation:
    reservation.bind(("127.0.0.1", 0))
    port = reservation.getsockname()[1]
api = f"http://127.0.0.1:{port}"
Path("alertmanager.yml").write_text(f'''route:
  receiver: capture
  group_by: [alertname, instance]
  group_wait: 1s
  group_interval: 2s
  repeat_interval: 10m
receivers:
- name: capture
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/notify'
    send_resolved: true
''')
subprocess.run(["./amtool", "check-config", "alertmanager.yml"], check=True)
started = now() - timedelta(seconds=1)
future = now() + timedelta(minutes=5)
log = (evidence / "alertmanager.log").open("w")
process = None

def wait_for(test, description, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Alertmanager exited; inspect its log")
        if test():
            return
        time.sleep(0.2)
    raise RuntimeError(f"Timeout: {description}")

def ready():
    try:
        with urlopen(api + "/-/ready", timeout=1) as response:
            return response.status == 200
    except OSError:
        return False

def submit(severity, summary, resolved=False):
    alert = {
        "labels": {"alertname": "IdentityProbe", "instance": "worker-a", "severity": severity},
        "annotations": {"summary": summary},
        "startsAt": stamp(started),
        "endsAt": stamp(now() - timedelta(seconds=1) if resolved else future),
    }
    with (evidence / "submissions.jsonl").open("a") as output:
        output.write(json.dumps(alert) + "\n")
    request = Request(api + "/api/v2/alerts", data=json.dumps([alert]).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=3) as response:
        if response.status != 200:
            raise RuntimeError(f"Unexpected submission status: {response.status}")

def live():
    with urlopen(api + "/api/v2/alerts", timeout=3) as response:
        alerts = json.load(response)
    # In this unsuppressed lab, select the lifecycle by future endsAt.
    return {a["labels"]["severity"]: a for a in alerts
            if datetime.fromisoformat(a["endsAt"].replace("Z", "+00:00")) > now()}

def snapshot(name):
    data = live()
    (evidence / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")
    return data

def notification(states, group_status=None):
    with lock:
        for event in events:
            body = event["body"]
            observed = {a["labels"]["severity"]: a["status"] for a in body["alerts"]}
            if observed == states and (group_status is None or body["status"] == group_status):
                return body
    return None

try:
    process = subprocess.Popen([
        "./alertmanager", "--config.file=alertmanager.yml", "--storage.path=state",
        f"--web.listen-address=127.0.0.1:{port}", "--cluster.listen-address=",
    ], stdout=log, stderr=subprocess.STDOUT)
    wait_for(ready, "readiness")
    submit("warning", "Queue delayed")
    wait_for(lambda: set(live()) == {"warning"}, "initial warning in API")
    first = snapshot("01-warning")
    original = first["warning"]["fingerprint"]
    wait_for(lambda: notification({"warning": "firing"}), "initial firing webhook")
    print("PASS initial: one warning identity and firing notification", flush=True)

    submit("warning", "Queue delay is 42 seconds")
    wait_for(lambda: live().get("warning", {}).get("annotations", {}).get("summary")
             == "Queue delay is 42 seconds", "updated annotation in API")
    annotated = snapshot("02-annotation")
    if set(annotated) != {"warning"} or annotated["warning"]["fingerprint"] != original:
        raise RuntimeError("Annotation update changed the alert identity")
    print("PASS annotation: same fingerprint, updated API summary", flush=True)

    submit("critical", "Queue delay escalated")
    wait_for(lambda: set(live()) == {"warning", "critical"}, "both label identities")
    changed = snapshot("03-label-change")
    if changed["warning"]["fingerprint"] != original or changed["critical"]["fingerprint"] == original:
        raise RuntimeError("Expected two different label fingerprints")
    wait_for(lambda: notification({"warning": "firing", "critical": "firing"}),
             "both firing alerts in one notification group")
    print("PASS label: two fingerprints coexist in one notification group", flush=True)

    target = "info" if "--wrong-resolution-label" in sys.argv else "critical"
    submit(target, "Critical condition ended", resolved=True)
    try:
        wait_for(lambda: set(live()) == {"warning"}, "critical resolved, warning remains")
    except RuntimeError:
        if process.poll() is None and "critical" in live():
            raise RuntimeError("FAIL resolution: original critical identity is still firing")
        raise
    snapshot("04-critical-resolved")
    wait_for(lambda: notification({"warning": "firing", "critical": "resolved"}, "firing"),
             "mixed firing/resolved notification")
    print("PASS partial recovery: critical resolved; warning still firing; group is firing", flush=True)

    submit("warning", "Original condition ended", resolved=True)
    wait_for(lambda: not live(), "no remaining firing identity")
    wait_for(lambda: notification({"warning": "resolved"}, "resolved"), "final recovery notification")
    snapshot("05-all-resolved")
    with lock:
        group_keys = {event["body"]["groupKey"] for event in events}
    if len(group_keys) != 1:
        raise RuntimeError("Expected one notification group despite different fingerprints")
    print("PASS final: both identities resolved independently; one group key", flush=True)
    (evidence / "result.txt").write_text("PASS annotation / label identity / independent recovery\n")
finally:
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    hook.shutdown()
    hook.server_close()
    log.close()
PYTHON
python3 drill.py
```

A successful run reports five PASS stages and writes `evidence/result.txt`. An API assertion, notification timeout, or unexpected process exit prevents that marker. The script refuses to overwrite an existing evidence directory; rerun in a fresh workspace with fresh storage.

The webhook records complete JSON and receive timestamps. A rare port collision before Alertmanager starts fails readiness; inspect `evidence/alertmanager.log` and rerun. The `finally` block stops the owned process and closes the webhook on normal completion or a handled exception. If forcibly killed, inspect and stop any remaining owned lab child before cleanup.

## 4. Read the evidence as two lifecycles in one group

```bash
cat evidence/result.txt
python3 - <<'PYTHON'
import json
from pathlib import Path
root = Path("evidence")
for name in ("01-warning", "02-annotation", "03-label-change",
             "04-critical-resolved", "05-all-resolved"):
    snapshot = json.loads((root / f"{name}.json").read_text())
    print(name, {severity: alert["fingerprint"] for severity, alert in snapshot.items()})
for line in (root / "notifications.jsonl").read_text().splitlines():
    event = json.loads(line)
    body = event["body"]
    print(event["at"], body["status"], body["groupKey"],
          [(a["labels"]["severity"], a["status"]) for a in body["alerts"]])
PYTHON
```

The first two snapshots should contain one warning entry with the same fingerprint; inspect `02-annotation.json` for the updated summary. The third contains warning and critical with different fingerprints. Resolving critical leaves warning in the fourth; resolving warning leaves the fifth empty.

The webhook evidence includes:

| Notification | Member states | Top-level status |
|---|---|---|
| Initial | warning firing | firing |
| After the label change | warning firing, critical firing | firing |
| After resolving critical | warning firing, critical resolved | firing |
| Final | warning resolved | resolved |

The order of members in the JSON is not significant. The checker compares mappings. It also requires one `groupKey` across the captured messages, demonstrating that a group key is not an individual alert fingerprint.

A receiver that only reads the headline could miss a member's recovery. A receiver that treats any resolved member as a complete group recovery could close too early. Review per-alert status and the group's overall status according to the integration's documented contract.

## 5. Prove resolution needs the exact labels

The negative control sends a resolved alert with `severity="info"` when it should resolve critical. All other test steps remain the same. Run in another directory so the correct evidence is preserved:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --wrong-resolution-label > regression.log 2>&1; then
    echo 'FAIL: wrong resolution label escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL resolution: original critical identity is still firing' \
    regression.log
)
```

Configuration validation still passes, and both original identities reach the receiver as firing. The wrong-label resolution does not resolve critical. The error is emitted only after the original critical identity is confirmed to remain firing; an unrelated startup failure is not accepted as this regression.

Inspect `negative-control/evidence/submissions.jsonl` and its log. The correct original script is unchanged. To repeat the correction, use a new directory and omit the switch.

## 6. Review real rule and label changes

Treat a label change as a lifecycle change during rule review. Compare the complete old/new label sets, including external labels and any transformations applied before Alertmanager. Do not assume that leaving the alert name unchanged preserves identity.

For a real change:

1. Preserve the current rule and routing configuration. Test the intended new label values against isolated destinations before rollout.
2. Check how the old identity stops firing and how its resolved notification is handled. Verify the new identity separately, including grouping, silences, inhibition, and downstream incident correlation where relevant.
3. Use Prometheus rule testing and runtime evidence for pending/firing transitions; this direct API lab does not test `for`, expression evaluation, or automatic resolution from a rule.
4. Roll out through the normal reviewed process, then inspect both per-alert identities and received recovery evidence. If acceptance fails, restore the previous configuration and verify actual state again. A configuration rollback does not erase the other identity's notification history.

Never send a false resolution to a real incident merely to make a dashboard look clean. This lab resolves only synthetic alerts in its disposable process.

## Troubleshooting and cleanup

| Symptom | Investigate |
|---|---|
| Critical appears while warning stays firing | Compare all labels; changing severity creates another identity in this test. |
| Annotation changes in the API but no immediate new message | Separate identity/state evidence from notification timing; inspect grouping and repeat behavior. |
| Group stays firing after one member resolves | Check whether another member is still firing before calling the group recovered. |
| Resolution does not affect the intended alert | Compare the exact original labels, start time, end time, and submitted payload. |
| Lab API passes but external incident state differs | Inspect the destination's correlation, acknowledgement, and closure rules independently. |

No production service or configuration was changed. Keep the workspace for review, or inspect the exact directory before deleting the disposable evidence and state:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deletion.
rm -r -- "$lab_dir"
```

## Official references

Reviewed November 29, 2026. Current documentation may include behavior added after the historical baseline; the pinned schema/configuration establish this lab's fields.

- [Alertmanager Alerts API: identity, annotations, timestamps, and client expectations](https://prometheus.io/docs/alerting/latest/alerts_api/).
- [Prometheus alerting rules: labels, annotations, and evaluation](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/).
- [Alertmanager grouping and receiver configuration](https://prometheus.io/docs/alerting/latest/configuration/).
- [Pinned Alertmanager 0.28.1 API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Pinned 0.28.1 configuration reference](https://github.com/prometheus/alertmanager/blob/v0.28.1/docs/configuration.md).
- [Official Alertmanager 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: measure annotation-only notification updates against the repeat interval.
