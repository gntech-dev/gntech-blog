---
title: "Test When Updated Alert Annotations Reach Notifications"
description: "Update an Alertmanager annotation, verify API state separately from delivery, and measure the later repeat notification carrying the new summary."
date: 2026-11-30T05:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager annotation update, repeat_interval, notification timing, alert deduplication, group_interval]
summary: "A loopback-only runtime lab separates an annotation's API update from its later appearance in a repeat notification, with captured timing evidence."
cover:
  image: "/images/posts/alertmanager-annotation-repeat/featured.webp"
  alt: "A notification envelope and folded note beside an unnumbered brass clock, with a home server and laptop overlooking a lake at dawn."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

The API shows the new alert summary, but the notification channel still shows the old one. That can be expected behavior: storing updated alert information and deciding to send another notification are separate operations.

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) measures that separation. We change only an annotation on one firing alert, keep its fingerprint and group unchanged, observe a quiet period, then inspect the next repeat's payload.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Official current configuration/API documentation and pinned notification implementation/API schema reviewed November 30, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed API, quiet-window, repeated-payload, identity, and receive-gap checks. A two-second repeat setting triggered the intended early-notification failure. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat on your intended deployed release. |
| Not exercised | No production alert, external paging, Prometheus rule evaluation, reload, replica, restart, retry failure, or exact delivery-time service guarantee. |

## 1. Separate updated state from a decision to notify

The [Alerts API reference](https://prometheus.io/docs/alerting/latest/alerts_api/) distinguishes identity labels from informational annotations. The [configuration reference](https://prometheus.io/docs/alerting/latest/configuration/) describes how grouping and repeat timers govern notification opportunities.

For this pinned implementation, the [deduplication decision](https://github.com/prometheus/alertmanager/blob/v0.28.1/notify/notify.go) checks firing/resolved identity sets and elapsed repeat time. Our runtime test verifies the observable result for one annotation-only update; it does not treat every future implementation as identical.

| Evidence | What it establishes |
|---|---|
| API returns the new summary | Alertmanager stored the annotation update. |
| Same fingerprint before and after | The tested alert identity stayed the same. |
| No second webhook during the guard | The update did not produce an immediate notification in that bounded period. |
| Later repeat contains the new summary | The receiver eventually observed the updated text. |
| Same group key and one firing member | A new group or lifecycle transition did not explain the repeat. |

This lab uses `group_wait: 1s`, `group_interval: 2s`, and `repeat_interval: 20s`. The repeat interval is a multiple of the group interval. Notification processing, successful-send bookkeeping, and transport add timing variation, so twenty seconds is a configured policy value, not an exact webhook arrival deadline.

## 2. Prepare a disposable workspace

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow about half a minute for the correct runtime test, plus downloads and the short negative control. Run all blocks in one Bash session. No root access, account, or credentials are needed.

Download from the official release and verify its exact checksum entry before extraction. This checks bytes against the release file, not an independent publisher signature.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-annotation-repeat-XXXXXX)"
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

Retain the checksum and version output. Use an approved current release for production and repeat the assertions there; this historical pin is only the reproducible lab baseline.

## 3. Measure one annotation-only change

The script starts its own Alertmanager and HTTP receiver on loopback, with clustering disabled. It validates the generated configuration first and waits for readiness. It then:

1. Captures the initial firing notification and its receipt time.
2. Submits the same labels and start/end times with a new summary.
3. Requires the API to show that summary with the same fingerprint.
4. Requires the capture count to stay at one until six seconds after the first receipt.
5. Waits for the next notification and requires the latest summary, unchanged fingerprint/group, and one firing member.

The API update must complete within two seconds of the first receipt so a slow preparation step cannot consume the quiet fixture. The repeat receive gap must be at least eighteen seconds—a two-second measurement margin below the configured twenty—and must arrive within the bounded wait. This is a regression check, not a general timing SLA. The actual gap is recorded rather than invented.

The receiver records UTC timestamps for reading and monotonic values for elapsed-time comparisons within this process. Monotonic values are not calendar timestamps and should not be compared across separate runs.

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
        event = {"at": stamp(now()), "mono": time.monotonic(), "body": body}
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
repeat_seconds = 2 if "--short-repeat" in sys.argv else 20
Path("alertmanager.yml").write_text(f'''route:
  receiver: capture
  group_by: [alertname, instance]
  group_wait: 1s
  group_interval: 2s
  repeat_interval: {repeat_seconds}s
receivers:
- name: capture
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/notify'
    send_resolved: false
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
        "labels": {"alertname": "AnnotationRepeatProbe", "instance": "worker-a", "severity": severity},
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

def captured():
    with lock:
        return list(events)

try:
    process = subprocess.Popen([
        "./alertmanager", "--config.file=alertmanager.yml", "--storage.path=state",
        f"--web.listen-address=127.0.0.1:{port}", "--cluster.listen-address=",
    ], stdout=log, stderr=subprocess.STDOUT)
    wait_for(ready, "readiness")
    submit("warning", "Initial queue delay")
    wait_for(lambda: len(captured()) == 1, "initial firing notification")
    first = captured()[0]
    original = snapshot("01-initial")["warning"]["fingerprint"]
    if first["body"]["alerts"][0]["annotations"]["summary"] != "Initial queue delay":
        raise RuntimeError("Initial webhook summary differs from fixture")
    print("PASS initial: firing notification captured", flush=True)

    submit("warning", "Queue delay is now 42 seconds")
    wait_for(lambda: live().get("warning", {}).get("annotations", {}).get("summary")
             == "Queue delay is now 42 seconds", "updated annotation in API")
    updated = snapshot("02-updated")
    if set(updated) != {"warning"} or updated["warning"]["fingerprint"] != original:
        raise RuntimeError("Annotation update changed identity")
    if time.monotonic() - first["mono"] > 2:
        raise RuntimeError("Annotation update was too slow for this timing fixture")
    print("PASS API: updated summary, unchanged fingerprint", flush=True)

    while time.monotonic() < first["mono"] + 6:
        if process.poll() is not None:
            raise RuntimeError("Alertmanager exited during quiet observation")
        if len(captured()) != 1:
            raise RuntimeError("FAIL quiet: notification repeated before the six-second guard")
        time.sleep(0.1)
    if len(captured()) != 1:
        raise RuntimeError("FAIL quiet: notification repeated before the six-second guard")
    print("PASS quiet: API changed but only one notification during guard", flush=True)

    wait_for(lambda: len(captured()) >= 2, "repeat notification", seconds=24)
    observed = captured()
    if len(observed) != 2:
        raise RuntimeError("Expected exactly one observed repeat before stopping")
    second = observed[1]
    delay = second["mono"] - first["mono"]
    if delay < 18:
        raise RuntimeError("Repeat arrived too early for the twenty-second fixture")
    for event in observed:
        body = event["body"]
        if len(body["alerts"]) != 1 or body["status"] != "firing":
            raise RuntimeError("Unexpected group membership or lifecycle change")
        if body["alerts"][0]["fingerprint"] != original:
            raise RuntimeError("Webhook fingerprint changed")
        if body["groupKey"] != first["body"]["groupKey"]:
            raise RuntimeError("Notification group key changed")
    if second["body"]["alerts"][0]["annotations"]["summary"] != "Queue delay is now 42 seconds":
        raise RuntimeError("Repeat did not carry the updated annotation")
    result = {"result": "PASS", "configured_repeat_seconds": repeat_seconds,
              "observed_receive_gap_seconds": round(delay, 6),
              "notifications_observed": len(observed), "fingerprint": original}
    (evidence / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"PASS repeat: latest summary arrived after {delay:.3f} seconds; same identity/group", flush=True)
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

A successful run prints four PASS stages and writes `evidence/result.json`. It stops immediately after checking the first observed repeat; it does not test an indefinite notification cadence.

The script refuses to overwrite an evidence directory. Use a fresh workspace and state directory for each run. A rare local port collision fails readiness; inspect `evidence/alertmanager.log` and retry in a new workspace. Its `finally` block stops the owned process and closes the webhook on normal completion or a handled exception. A forced kill can leave a child process; inspect and stop that owned lab process before cleanup.

The firing alert has a five-minute future end time, comfortably beyond this short observation. There is no background resend loop or production sender implementation. The official API documentation recommends Prometheus alerting rules for normal operation and describes resend expectations for clients.

## 4. Inspect the state and notification evidence

```bash
cat alertmanager.yml
cat evidence/result.json
python3 - <<'PYTHON'
import json
from pathlib import Path
root = Path("evidence")
for name in ("01-initial", "02-updated"):
    data = json.loads((root / f"{name}.json").read_text())
    alert = data["warning"]
    print(name, alert["fingerprint"], alert["annotations"]["summary"])
for line in (root / "notifications.jsonl").read_text().splitlines():
    event = json.loads(line)
    body = event["body"]
    print(event["at"], body["groupKey"], body["status"],
          [(a["fingerprint"], a["annotations"]["summary"]) for a in body["alerts"]])
PYTHON
```

The API snapshots should show the same fingerprint with different summaries. The two captured notifications should share the group key and fingerprint: the first carries `Initial queue delay`, and the repeat carries `Queue delay is now 42 seconds`.

Read the measured gap in `result.json` alongside the configured timers. In a local preparation run it was approximately twenty seconds, but your measured result may differ. The test does not promise delivery exactly twenty seconds after either receipt or the annotation update.

The annotation update is not an event log. This test changes it once; it does not prove that every intermediate summary in a rapidly changing sequence will produce a message. If operators need a durable change history, record it separately from repeated alert notifications.

## 5. Prove the quiet guard detects an early repeat

The lab-only switch changes `repeat_interval` to two seconds while leaving the label identity, group, and summary update intact. It should still pass configuration validation and the API assertion, but fail the six-second notification guard.

Run the mutation in another directory to preserve the correct run's evidence:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --short-repeat > regression.log 2>&1; then
    echo 'FAIL: short repeat escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL quiet: notification repeated before the six-second guard' \
    regression.log
)
```

Inspect its configuration and `negative-control/evidence/notifications.jsonl`. The exact error check rejects an unrelated download or startup failure as proof. This mutation shows that the guard notices a repeat policy too short for the intended quiet period. It does **not** establish that the annotation itself caused the early repeat.

The original script is unchanged. To verify the correction again, copy it and the binaries into a fresh directory and run without the switch.

## 6. Apply the result to a notification policy

Do not use annotation changes as an assumed “notify now” mechanism. Check identity, state, and actual delivery separately when debugging a stale-looking message.

For a real change:

1. Preserve the current complete configuration. Inspect effective route inheritance and the group/repeat timers for the actual receiver, not just the root settings.
2. Validate the candidate with the matching amtool and test it at an isolated destination. Record the API update time, actual receive times, and payload text.
3. Include new firing members, recoveries, receiver failures, and restarts in separate acceptance cases. Those can change notification behavior and are outside this annotation-only test.
4. Roll out through the normal reviewed change process. If acceptance fails, restore the previous complete configuration through the same validated procedure and verify synthetic delivery again. This lab performs no production reload.

Changing labels to force a fresh notification changes identity and may affect routing, grouping, suppression, and recovery. Treat that as a separate policy decision, not a workaround for an updated summary that has not repeated yet.

## Troubleshooting and cleanup

| Symptom | Investigate |
|---|---|
| API still shows the old summary | Submitted labels, payload, API response, and which Alertmanager instance was queried. |
| API changed but channel has no new message | Group/repeat policy, deduplication history, suppression, and receiver delivery evidence. |
| A repeat arrives during the quiet guard | Effective repeat interval, unexpected lifecycle/member changes, duplicate destinations, and captured payloads. |
| Repeat arrives but summary is old | Actual submitted annotation, template field selection, loaded version/configuration, and downstream formatting. |
| Timing fixture fails on a busy host | Inspect actual logs and measured delays; do not widen assertions merely to hide a failure. |

No production service or configuration was changed. Retain the workspace for review, or inspect the exact path and remove the disposable files after its processes have stopped:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deletion.
rm -r -- "$lab_dir"
```

## Official references

Reviewed November 30, 2026. Current docs can describe features newer than the historical baseline; pinned implementation/schema links establish the lab behavior and fields.

- [Alertmanager grouping and repeat intervals](https://prometheus.io/docs/alerting/latest/configuration/).
- [Alerts API: annotations, identity, and client expectations](https://prometheus.io/docs/alerting/latest/alerts_api/).
- [Alertmanager 0.28.1 notification deduplication decision](https://github.com/prometheus/alertmanager/blob/v0.28.1/notify/notify.go).
- [Pinned 0.28.1 API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official Alertmanager 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: measure repeat timing when the repeat interval is not a multiple of the group interval.
