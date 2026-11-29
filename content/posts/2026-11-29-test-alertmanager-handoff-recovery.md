---
title: "Test Recovery Notifications Across an Alertmanager Handoff"
description: "Keep one alert firing across a day/night handoff, resolve the same alert, and verify recovery delivery with a send_resolved regression control."
date: 2026-11-29T05:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager resolved notifications, receiver handoff recovery, send_resolved, Alertmanager alert identity]
summary: "A loopback-only runtime lab follows one alert from night firing through day ownership to recovery, with identity checks and captured webhook evidence."
cover:
  image: "/images/posts/alertmanager-handoff-recovery/featured.webp"
  alt: "An incident envelope beneath a brass arch beside a cream recovery card with a green check, with a home server and laptop overlooking a lake at dawn."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

A new alert can reach the right team after a shift change while an older incident never receives a useful recovery message. Testing fresh alerts on each side of a schedule does not answer what happens to the alert that was already firing.

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) follows one synthetic alert across a receiver handoff. We preserve its labels and start time, wait for both teams to see it firing at their respective times, then resolve that same alert while the day route is active.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Official current/pinned configuration references and the pinned v2 API schema reviewed November 29, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed the firing/handoff/day-recovery drill. Disabling day recovery still passed configuration validation but failed the recovery assertion while the control receiver resolved. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat on the release you intend to deploy. |
| Not exercised | No production incident, external incident system, acknowledgement, real shift schedule, reload, replica, daylight-saving transition, or long-term replay guarantee. These are captured loopback webhook observations. |

## 1. Define the recovery question

The [official configuration reference](https://prometheus.io/docs/alerting/latest/configuration/) separates two controls: route time restrictions determine when notifications may proceed, and each integration's `send_resolved` setting determines whether recovery notifications are sent. Enabling recovery does not bypass a muted route.

This lab uses complementary routes with the same matcher: day is active during one generated UTC minute and continues matching; night is muted during that same minute. A third receiver always observes a control alert. The names “day” and “night” describe ownership roles, not the host's current local time.

| Stage | Handoff alert | Expected observations |
|---|---|---|
| Before opening | Firing, with a future `endsAt` | Night and control receive firing; day does not. |
| After opening | Still the same firing alert; no new submission | Day receives firing. |
| Resolution inside day window | Same labels and `startsAt`, past `endsAt` | Day and control receive resolved; night stays quiet while muted. |
| Brief observation after closing | Already resolved | Record whether any night recovery arrived; do not assume a replay. |

The last row is an observation, not a pass condition about a universal replay policy. A team that received the original firing message might not receive recovery while its route is muted. Plan how operators reconcile incident state independently of chat or webhook history.

## 2. Prepare an isolated lab

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow roughly two to three minutes for the correct run, with extra margin near midnight. The regression run below starts in parallel in a separate directory to avoid waiting through the clock window twice.

Run all blocks in one Bash session. No root access, account, or credentials are needed. The script uses the real UTC clock without changing it; keep that clock synchronized and stable. Both listeners bind to loopback and cluster listening is disabled.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-handoff-recovery-XXXXXX)"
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

The checksum verifies bytes against the official release file; it is not an independent publisher signature. Retain it and the version output with your evidence. Use an approved current release in production and repeat the assertions there.

## 3. Follow one identity through the handoff

The script writes the complete configuration and validates it before starting Alertmanager. It uses short lab grouping timers and a ten-minute repeat interval. The generated UTC minute is constrained to a specific date; midnight handling avoids a wrapping range. Each run uses a new state directory.

The handoff and control alerts have separate `scope` labels. Within each scope, the labels, annotations, and `startsAt` remain unchanged between firing and resolved submissions. Only `endsAt` changes. A changed label would create a different alert identity and would not prove that the original incident recovered.

The script waits for actual firing delivery before resolving anything. It checks the recovery message's status and saves the full webhook body. It also compares the handoff labels, parsed start times, and fingerprint across the captured day/night messages. The future end time on the firing submission is long enough for the short drill; there is no background resubmission loop.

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
evidence.mkdir()  # Refuse to overwrite a previous run.
lock = threading.Lock()
events = []

def now():
    return datetime.now(UTC)

def stamp(value):
    return value.isoformat().replace("+00:00", "Z")

class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        event = {"at": stamp(now()), "path": self.path, "body": body}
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
    api_port = reservation.getsockname()[1]
api = f"http://127.0.0.1:{api_port}"
start = now().replace(second=0, microsecond=0) + timedelta(minutes=1)
if (start - now()).total_seconds() < 30:
    start += timedelta(minutes=1)
# Keep the minute window within one UTC date, even near midnight.
if start.hour == 23 and start.minute == 59:
    start += timedelta(minutes=1)
end = start + timedelta(minutes=1)
window = {"start": stamp(start), "end": stamp(end), "api": api}
(evidence / "window.json").write_text(json.dumps(window, indent=2) + "\n")
config = f'''route:
  receiver: discard
  group_by: [scope, case]
  group_wait: 1s
  group_interval: 2s
  repeat_interval: 10m
  routes:
  - receiver: day
    matchers: ['scope="handoff"']
    active_time_intervals: [lab-window]
    continue: true
  - receiver: night
    matchers: ['scope="handoff"']
    mute_time_intervals: [lab-window]
  - receiver: control
    matchers: ['scope="control"']
receivers:
- name: discard
- name: day
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/day'
    send_resolved: true
- name: night
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/night'
    send_resolved: true
- name: control
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/control'
    send_resolved: true
time_intervals:
- name: lab-window
  time_intervals:
  - times:
    - start_time: '{start:%H:%M}'
      end_time: '{end:%H:%M}'
    days_of_month: ['{start.day}']
    months: ['{start.month}']
    years: ['{start.year}']
    location: UTC
'''
if "--no-day-resolved" in sys.argv:
    needle = f"/day'\n    send_resolved: true"
    config = config.replace(needle, f"/day'\n    send_resolved: false")
Path("alertmanager.yml").write_text(config)
subprocess.run(["./amtool", "check-config", "alertmanager.yml"], check=True)
log = (evidence / "alertmanager.log").open("w")
process = None

def wait_for(test, seconds, description):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Alertmanager exited; inspect evidence/alertmanager.log")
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

def seen(receiver, status):
    with lock:
        return [event for event in events if event["path"] == "/" + receiver
                and event["body"].get("status") == status
                and any(alert["status"] == status for alert in event["body"]["alerts"])]

incident_start = now() - timedelta(seconds=1)
labels = {scope: {"alertname": "HandoffRecoveryProbe", "scope": scope, "case": "one"}
          for scope in ("handoff", "control")}

def send(resolved=False):
    ends = now() - timedelta(seconds=1) if resolved else end + timedelta(minutes=2)
    alerts = [{"labels": labels[scope],
               "annotations": {"summary": "Synthetic handoff recovery probe"},
               "startsAt": stamp(incident_start), "endsAt": stamp(ends)}
              for scope in ("handoff", "control")]
    (evidence / ("resolved-submission.json" if resolved else "firing-submission.json")).write_text(
        json.dumps(alerts, indent=2) + "\n")
    with urlopen(Request(api + "/api/v2/alerts", data=json.dumps(alerts).encode(),
                         headers={"Content-Type": "application/json"}), timeout=3) as response:
        if response.status != 200:
            raise RuntimeError(f"Unexpected submission status: {response.status}")

def pause_until(target):
    while now() < target:
        if process.poll() is not None:
            raise RuntimeError("Alertmanager exited during boundary wait")
        time.sleep(min(0.2, max(0, (target - now()).total_seconds())))

try:
    process = subprocess.Popen([
        "./alertmanager", "--config.file=alertmanager.yml",
        "--storage.path=state", f"--web.listen-address=127.0.0.1:{api_port}",
        "--cluster.listen-address=", "--log.level=debug",
    ], stdout=log, stderr=subprocess.STDOUT)
    wait_for(ready, 8, "readiness")
    if (start - now()).total_seconds() < 20:
        raise RuntimeError("Insufficient pre-window margin; rerun in a new directory")
    print("UTC day window:", stamp(start), "to", stamp(end), flush=True)
    send()
    wait_for(lambda: seen("night", "firing") and seen("control", "firing"), 8,
             "initial night and control firing notifications")
    if now() >= start or seen("day", "firing"):
        raise RuntimeError("Unexpected day notification before opening")
    print("PASS before: night and control received firing", flush=True)
    pause_until(start + timedelta(seconds=2))
    wait_for(lambda: seen("day", "firing"), 10, "day firing after handoff")
    if now() >= end - timedelta(seconds=20):
        raise RuntimeError("Insufficient resolution margin inside day window")
    print("PASS handoff: day received the same still-firing alert without resubmission", flush=True)
    send(resolved=True)
    wait_for(lambda: seen("control", "resolved"), 8, "control resolved notification")
    try:
        wait_for(lambda: seen("day", "resolved"), 8, "day resolved notification")
    except RuntimeError as error:
        raise RuntimeError("FAIL recovery: control resolved but day receiver did not") from error
    time.sleep(4)
    if now() >= end or seen("night", "resolved"):
        raise RuntimeError("Unexpected night recovery while its route is muted")
    print("PASS resolution: day and control resolved; night recovery quiet while muted", flush=True)
    pause_until(end + timedelta(seconds=2))
    time.sleep(6)
    print("Observed night resolved deliveries after reopening:",
          len(seen("night", "resolved")), flush=True)
    fingerprints = set()
    with lock:
        for event in events:
            if event["path"] not in ("/day", "/night"):
                continue
            for alert in event["body"]["alerts"]:
                if alert["labels"] != labels["handoff"]:
                    raise RuntimeError("Handoff labels changed between notifications")
                observed_start = datetime.fromisoformat(alert["startsAt"].replace("Z", "+00:00"))
                if abs((observed_start - incident_start).total_seconds()) > 0.001:
                    raise RuntimeError("Incident start changed between notifications")
                fingerprints.add(alert["fingerprint"])
    if len(fingerprints) != 1:
        raise RuntimeError("Expected one handoff fingerprint across firing and recovery")
    print("PASS identity: labels, start time and fingerprint stayed consistent", flush=True)
    (evidence / "result.txt").write_text("PASS firing / handoff / day recovery / identity\n")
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
```

A free local API port is selected before startup. A rare collision fails readiness; inspect the log and rerun in a fresh workspace. The evidence directory must not exist, so previous results are not overwritten.

## 4. Run the correct configuration and a recovery regression

The regression changes only the day webhook's `send_resolved` value to false. It still receives the firing notification, and the always-active control receiver still receives recovery. That isolates a missing-recovery configuration error from a failed resolution submission or a dead webhook.

The two runs use separate configurations, process storage, ports, and evidence directories. The parent shell waits for the regression result as well as the correct run. A successful regression check requires the exact expected error; any unrelated failure is rejected.

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --no-day-resolved > regression.log 2>&1; then
    echo 'FAIL: disabled day recovery escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL recovery: control resolved but day receiver did not' \
    regression.log
) &
negative_pid=$!
python3 drill.py
wait "$negative_pid"
```

The correct run reports firing before the window, firing at day handoff without resubmission, day/control recovery, the observed count of night recovery deliveries, and a final identity PASS. It writes `evidence/result.txt` only after those checks complete. The negative run reports the required missing-day-recovery error after first receiving firing.

The script's `finally` block stops its owned Alertmanager process and closes the local webhook after normal completion or a handled exception. If forcibly interrupted, inspect and stop any remaining owned lab child before deleting its files.

## 5. Inspect the lifecycle evidence

```bash
cat evidence/window.json
cat evidence/result.txt
python3 - <<'PYTHON'
import json
from pathlib import Path
root = Path("evidence")
firing = json.loads((root / "firing-submission.json").read_text())
resolved = json.loads((root / "resolved-submission.json").read_text())
for old, new in zip(firing, resolved):
    assert old["labels"] == new["labels"]
    assert old["startsAt"] == new["startsAt"]
for line in (root / "notifications.jsonl").read_text().splitlines():
    event = json.loads(line)
    print(event["at"], event["path"], event["body"]["status"],
          [(a["fingerprint"], a["status"]) for a in event["body"]["alerts"]])
PYTHON
cat negative-control/regression.log
```

Read `alertmanager.yml` in both directories to confirm the one changed integration setting. The original `evidence/alertmanager.log` and the negative run's corresponding log help distinguish delivery decisions from startup failures.

The correct run requires day recovery **inside** its active window and no night recovery during the immediate muted observation. It then observes for six seconds after reopening. Record that count with the tested version; a zero count does not establish that recovery will never arrive under every configuration or release. Do not treat reopening as an assured replay mechanism.

The control notification proves that this local receiver observed a resolved alert. It does not prove that an external incident system closed a ticket, cleared an acknowledgement, or correlated two different receiver integrations to the same incident.

## 6. Make recovery ownership explicit

Treat alert identity, notification destination, and downstream incident state as separate responsibilities. The same fingerprint in two receiver payloads is useful evidence, but the downstream system still needs its own stable correlation and closure policy.

For a real rollout:

1. Preserve the current full configuration. Review time-zone rules, sibling continuation, grouping timers, and every integration's recovery setting together.
2. Validate the candidate with the matching amtool, then run the lifecycle test against isolated destinations. Include resolution immediately before/after a shift change and a long-lived alert spanning multiple shifts in separate acceptance cases.
3. Inspect received payloads and downstream incident state. Agree which team owns closure when the original recipient is no longer active. An always-observing incident integration may help, but it is a separate design requiring its own delivery and correlation tests.
4. Roll out through the normal reviewed change process. Verify fresh firing and recovery evidence afterward; this lab performs no production reload.
5. If acceptance fails, restore the previous complete configuration through the same validated process and verify synthetic delivery again. Do not change labels to force an apparent resolution or send a false recovery for a real incident.

## Troubleshooting and cleanup

| Symptom | Investigate |
|---|---|
| Day receives firing but no recovery; control resolves | Day integration's `send_resolved`, active interval, actual payload, and delivery logs. |
| Neither control nor day receives recovery | Same labels/start time, a past `endsAt`, submission status, grouping cadence, and webhook availability. |
| Different fingerprints across handoff | Compare complete label sets; changing an ownership label can create another alert. |
| Original night recipient lacks recovery | Inspect time restrictions and downstream closure policy; enabling `send_resolved` does not bypass muting. |
| Resolution margin check fails | Rerun in a fresh workspace on a stable clock; do not accelerate by changing host time. |

The bounded waits intentionally fail instead of guessing success. No production services or credentials were used. Keep the workspace for review, or inspect its exact path and remove it once both runs have stopped:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deleting disposable evidence and state.
rm -r -- "$lab_dir"
```

## Official references

Reviewed November 29, 2026. Current docs may include features newer than this historical lab release; pinned references establish the fields and payload shape used here.

- [Alertmanager route time restrictions and integration recovery settings](https://prometheus.io/docs/alerting/latest/configuration/).
- [Alertmanager 0.28.1 configuration reference](https://github.com/prometheus/alertmanager/blob/v0.28.1/docs/configuration.md).
- [Pinned v2 alert submission schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official Alertmanager 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: test notification behavior when alert labels change during an incident.
