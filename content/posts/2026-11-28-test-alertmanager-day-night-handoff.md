---
title: "Test an Alertmanager Day/Night Receiver Handoff"
description: "Verify complementary Alertmanager day/night routes with real UTC boundary probes and catch the missing-continue routing gap before rollout."
date: 2026-11-28T17:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager day night routing, active_time_intervals, mute_time_intervals, Alertmanager continue, receiver handoff]
summary: "A loopback-only lab checks night/day/night notification ownership and exposes the routing gap caused by omitting continue on a time-restricted sibling."
cover:
  image: "/images/posts/alertmanager-day-night-handoff/featured.webp"
  alt: "Two notification envelopes in warm and cool illuminated trays joined by a brass bridge, beside a homelab server and laptop at twilight."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

A day receiver can stop notifying at the right time while the night receiver never takes over. The trap is in route traversal: a matching route can stop sibling matching even while its time restriction prevents delivery.

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) tests a two-receiver handoff. We use the same named interval to activate one route and mute the other, keep matching through both siblings, and check actual loopback notifications before, inside, and after a short UTC window.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Current official configuration documentation and the pinned configuration/API schema reviewed November 28, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed configuration validation and three runtime probes. Omitting `continue` still passed configuration validation but produced the intended missing-night-delivery failure while control delivery worked. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat the drill with your intended deployed release. |
| Not exercised | No production receiver, external paging, real shift schedule, reload, replica, daylight-saving transition, or continuous boundary coverage. These are fresh-alert samples with bounded observation periods. |

## 1. Make the two time policies complementary

The [official routing reference](https://prometheus.io/docs/alerting/latest/configuration/) explains that time restrictions affect delivery, while `continue` controls whether a matching sibling stops route traversal. An inactive or muted route still participates in matching.

Here the words **day** and **night** are receiver names. The artificial “day” lasts one minute; the rest of the generated calendar window's complement belongs to “night.” We are testing the routing mechanism, not prescribing an on-call schedule.

| Ordered child route | Matcher | Time policy | Traversal |
|---|---|---|---|
| `day` | `scope="handoff"` | `active_time_intervals: [lab-window]` | `continue: true` reaches the next sibling. |
| `night` | `scope="handoff"` | `mute_time_intervals: [lab-window]` | Default stop after matching. |
| `control` | `scope="control"` | Always active | Independent synthetic delivery comparison. |

Both handoff routes see the same alert labels. During the window, day may notify and night is muted. Outside it, day is inactive and night may notify. Without the first route's `continue: true`, the matching day route prevents the night route from being reached even when day is inactive.

The root receiver has no integrations and no time restrictions. It handles unmatched test alerts without contacting anything. All three webhook destinations are paths on the same disposable local HTTP server. This isolates the routing behavior; it does not compare availability of separate external providers.

## 2. Prepare a disposable workspace

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow roughly two to three minutes per correct run, with extra margin near midnight. Keep the host clock synchronized and stable. No command changes it.

Run the blocks in one Bash session. No root access, production configuration, account, or credentials are needed. Verify the official release archive before extracting it. The release checksum checks byte integrity against that file, not an independent publisher signature.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-handoff-XXXXXX)"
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

The historical version makes this lab repeatable. Use an approved current release for production and retest its behavior rather than treating this pin as an upgrade recommendation.

## 3. Run fresh probes on each side of the handoff

The script creates the complete configuration, validates it, then starts its own Alertmanager and webhook. Both bind to loopback; cluster listening is disabled. It selects local ports, records the UTC interval, and waits for readiness. A port collision during startup fails the test; inspect the log and rerun in a new workspace.

The named interval includes the generated UTC date and one minute of that day. Midnight handling avoids a wrapping time range. `group_wait: 1s`, `group_interval: 2s`, and `repeat_interval: 10m` are deliberately short lab settings, not suggested production values.

Each phase submits one `scope="handoff"` alert and one control alert, with a distinct `phase` label. Alerts expire after fifteen seconds, and resolved notifications are disabled. The before and inside probes must expire before the next boundary, so an earlier still-firing group cannot obscure which fresh probe is being checked.

The verifier requires the expected receiver and the control path to deliver, then checks that the other receiver remains quiet for the short observation period. It also checks received timestamps against the expected period. Missing delivery and unexpected delivery are different failures.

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
  group_by: [scope, phase]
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
    send_resolved: false
- name: night
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/night'
    send_resolved: false
- name: control
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/control'
    send_resolved: false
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
if "--without-continue" in sys.argv:
    config = config.replace("    continue: true\n", "")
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

def seen(scope, phase):
    with lock:
        return [event for event in events if event["path"] == "/" + scope
                and event["body"]["groupLabels"].get("phase") == phase]

def send(phase):
    alerts = [{
        "labels": {"alertname": "WindowProbe", "scope": scope, "phase": phase},
        "annotations": {"summary": f"Synthetic {scope} {phase} probe"},
        "startsAt": stamp(now() - timedelta(seconds=1)),
        "endsAt": stamp(now() + timedelta(seconds=15)),
    } for scope in ("handoff", "control")]
    with urlopen(Request(api + "/api/v2/alerts", data=json.dumps(alerts).encode(),
                         headers={"Content-Type": "application/json"}), timeout=3) as response:
        if response.status != 200:
            raise RuntimeError(f"Unexpected alert submission status: {response.status}")

def pause_until(target):
    while now() < target:
        if process.poll() is not None:
            raise RuntimeError("Alertmanager exited during boundary wait")
        time.sleep(min(0.2, max(0, (target - now()).total_seconds())))

def probe(phase, expected, unexpected):
    sent = now()
    send(phase)
    wait_for(lambda: seen("control", phase), 5, f"{phase} control delivery")
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline and not seen(expected, phase):
        if process.poll() is not None:
            raise RuntimeError("Alertmanager exited during handoff probe")
        time.sleep(0.2)
    if not seen(expected, phase):
        raise RuntimeError(f"FAIL {phase}: control delivered but {expected} receiver did not")
    time.sleep(3)
    if seen(unexpected, phase):
        raise RuntimeError(f"FAIL {phase}: unexpected {unexpected} notification")
    for event in seen(expected, phase):
        received = datetime.fromisoformat(event["at"].replace("Z", "+00:00"))
        inside = start <= received < end
        if inside != (expected == "day"):
            raise RuntimeError(f"FAIL {phase}: delivery timestamp outside expected period")
    print(f"PASS {phase}: {expected} delivered; {unexpected} quiet; control delivered", flush=True)
    return sent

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
    before_sent = probe("before", "night", "day")
    if before_sent + timedelta(seconds=15) >= start:
        raise RuntimeError("Before probe could straddle opening; rerun in a new directory")
    pause_until(start + timedelta(seconds=2))
    inside_sent = probe("inside", "day", "night")
    if inside_sent + timedelta(seconds=15) >= end:
        raise RuntimeError("Inside probe could straddle closing; rerun in a new directory")
    pause_until(end + timedelta(seconds=2))
    probe("after", "night", "day")
    (evidence / "result.txt").write_text("PASS night / day / night handoff\n")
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

Expect these messages and a success marker in `evidence/result.txt`:

```text
PASS before: night delivered; day quiet; control delivered
PASS inside: day delivered; night quiet; control delivered
PASS after: night delivered; day quiet; control delivered
```

The script refuses to overwrite an existing evidence directory. Keep each run in a new workspace with clean storage. The `finally` block stops its child Alertmanager and closes the webhook on normal completion or a handled exception. A forced kill can leave a child process; inspect and stop that owned lab process before deleting its files.

Readiness is only a startup gate. The webhook observations separately establish which receiver actually sent a notification. The quiet periods are finite evidence for the sampled groups, not a proof of exactly-once delivery or zero interruption at every instant.

## 4. Inspect the generated routes and deliveries

The configuration and window file contain the actual date, minute, and local endpoint used. Keep them alongside the captured notifications when reviewing the result.

```bash
cat alertmanager.yml
cat evidence/window.json
cat evidence/result.txt
python3 - <<'PYTHON'
import json
from pathlib import Path
for line in Path("evidence/notifications.jsonl").read_text().splitlines():
    event = json.loads(line)
    print(event["at"], event["path"], event["body"]["groupLabels"])
PYTHON
```

| Probe phase | Expected handoff path | Expected absent path during its check |
|---|---|---|
| `before` | `/night` | `/day` |
| `inside` | `/day` | `/night` |
| `after` | `/night` | `/day` |

There should also be `/control` delivery for each phase. Receive times are recorded by the local HTTP server, not a paging provider. `evidence/alertmanager.log` retains the process log for diagnosis.

This tests receiver ownership for fresh short-lived alerts. A long-lived incident may notify both teams over time as ownership changes; notification history is not a global exactly-once guarantee across receivers. Test that separate acceptance case before relying on it operationally.

## 5. Expose the routing gap intentionally

Remove only the first route's continuation using the script's lab-only switch. Leave the complementary interval definitions intact. Use another workspace to preserve the correct run's evidence:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --without-continue > regression.log 2>&1; then
    echo 'FAIL: missing continue escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL before: control delivered but night receiver did not' \
    regression.log
)
```

Configuration validation still succeeds. The before-window control alert delivers, but its handoff peer matches the inactive day route and stops there. The night route receives no opportunity to notify. The exact error check prevents an unrelated startup or download error from being mistaken for this regression.

Read `negative-control/regression.log` and its notification capture. They should show successful control delivery without the expected night delivery. The original script and positive evidence remain unchanged. To verify the correction again, copy the original script and binaries into a fresh directory and run without the switch.

## 6. Review a real day/night policy

Use one reviewed named interval for the day route's active period and the night route's muted period. Specify the intended IANA time zone. Review holidays, weekends, and daylight-saving transitions explicitly; a single UTC minute does not exercise them.

Before changing a live receiver:

1. Preserve the current complete configuration and record the target version. Validate the candidate with the matching amtool.
2. Review sibling order, matchers, continuation, grouping, repeat timers, and both interval references together. A clean syntax check does not verify team ownership.
3. Point the candidate at isolated test destinations and inspect both sides of each intended schedule transition. Include long-lived alerts, resolution during handoff, delayed sends, and unavailable receivers in separate tests.
4. Use the normal controlled rollout/reload process only after the acceptance results are reviewed. Verify a new synthetic notification at the isolated destinations afterward.
5. If acceptance fails, restore the previous complete configuration through the same validated process, then verify delivery again. Do not repair production coverage by silently removing time restrictions or broadening unrelated routes.

The documented start is inclusive and end exclusive, but grouping and transport add delay. These probes occur away from the exact boundary. They cannot certify a gap-free real on-call service or predict how an in-flight notification finishes during a shift change.

## Troubleshooting and cleanup

| Symptom | Investigate |
|---|---|
| Control delivers, but night is silent before the window | First matching sibling's `continue`, matcher overlap, and night receiver configuration. |
| Both teams notify for a fresh phase | Complementary interval names, time zones, date constraints, and loaded configuration. |
| Neither control nor handoff notifies | Readiness, process log, local ports, webhook server, and submission failures. |
| Probe could straddle a boundary | Use a fresh run with startup margin and a stable clock; do not adjust the host time. |
| Lab passes but real handoff fails | Compare deployed configuration/version and inspect provider delivery separately. |

No production services or configurations are changed by this lab. Keep the directory for evidence, or review its exact path and remove it after its owned processes have stopped:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deleting the disposable files.
rm -r -- "$lab_dir"
```

## Official references

Reviewed November 28, 2026. Current documentation can describe behavior added after the historical baseline; pinned files establish the lab fields and API shape.

- [Alertmanager route traversal and active/mute intervals](https://prometheus.io/docs/alerting/latest/configuration/).
- [Alertmanager 0.28.1 configuration reference](https://github.com/prometheus/alertmanager/blob/v0.28.1/docs/configuration.md).
- [Pinned v2 alert API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official Alertmanager 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: verify resolved notifications for an alert that spans a receiver handoff.
