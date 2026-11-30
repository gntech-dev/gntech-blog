---
title: "Measure Alertmanager Repeat Timing on the Group Interval Grid"
description: "Measure repeated webhook deliveries when seven- and eleven-second repeat intervals share a four-second group interval, with unchanged-alert checks and a regression control."
date: 2026-11-30T17:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager repeat interval rounding, group_interval, repeat_interval, notification timing]
summary: "A loopback-only runtime lab measures successive repeat deliveries for intervals that are not multiples of the group interval."
cover:
  image: "/images/posts/alertmanager-repeat-rounding/featured.webp"
  alt: "A wooden metronome beside two notification envelopes in brass trays on a desk with a homelab server and laptop overlooking a lake at dusk."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

A seven-second repeat setting does not mean another notification will arrive exactly seven seconds later. Alertmanager checks for repeat eligibility on its group-processing cadence. If that cadence is four seconds, the next suitable opportunity can be around eight seconds.

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) measures that behavior with two unchanged synthetic alerts. One route requests seven-second repeats and the other eleven-second repeats. Both inherit a four-second group interval, and a local webhook records successive receive gaps.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Official current configuration/API documentation and pinned notification/dispatch implementation and API schema reviewed November 30, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed configuration validation, payload-stability checks, and successive receive-gap assertions near eight and twelve seconds. A faster-repeat mutation triggered the intended timing failure. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat on the release you intend to deploy. |
| Not exercised | No production alert, external paging, Prometheus rule evaluation, retry failure, reload, replica, restart, or exact delivery-time guarantee. |

## 1. Think in notification opportunities

The [official configuration reference](https://prometheus.io/docs/alerting/latest/configuration/) explains that repeat eligibility is checked after group intervals and that a repeat interval not divisible by the group interval is rounded up to its next multiple. For these two fixtures:

| Route fixture | Group interval | Configured repeat | Expected eligibility spacing |
|---|---|---|---|
| `seven` | 4 seconds | 7 seconds | 8 seconds |
| `eleven` | 4 seconds | 11 seconds | 12 seconds |

At the four-second opportunity, seven seconds have not elapsed. At the next opportunity, around eight seconds, they have. The eleven-second setting similarly waits for an opportunity around twelve seconds.

![Illustrative eligibility grid after a first notification: group checks every four seconds, seven-second repeats at eight-second steps, and eleven-second repeats at twelve-second steps.](/images/posts/alertmanager-repeat-rounding/eligibility-grid.svg)

*This is an idealized eligibility model for unchanged firing groups, not a measured timeline. Actual webhook receive times include processing and transport delay.*

The [pinned notification implementation](https://github.com/prometheus/alertmanager/blob/v0.28.1/notify/notify.go) compares notification history and elapsed repeat time. The [pinned dispatcher](https://github.com/prometheus/alertmanager/blob/v0.28.1/dispatch/dispatch.go) schedules group processing. Our test measures their observable result without pretending that receive timestamps are the internal eligibility timestamps.

New members, recoveries, suppression, retries, and restarts can change notification behavior. We hold those conditions out of this fixture.

## 2. Prepare a disposable lab

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow roughly half a minute for the correct runtime test, plus downloads and the short negative control. Run all blocks in one Bash session. No root access, account, or credentials are needed.

Verify the official release archive before extracting it. The checksum checks byte integrity against the release file; it is not an independent publisher signature.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-repeat-rounding-XXXXXX)"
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

Keep the checksum and version output with your evidence. Use an approved current production release and rerun the assertions there; this historical pin is only the reproducible lab baseline.

## 3. Capture successive repeats with stable inputs

The script writes the complete configuration, validates it, and starts its own Alertmanager and webhook on loopback. Clustering is disabled. Child routes inherit `group_wait: 1s`, `group_interval: 4s`, grouping, and the capture receiver, while overriding their repeat intervals.

One API submission creates two separate groups using the `scope` label. Each alert has a five-minute future end time, so it stays firing throughout the short observation. Nothing changes its labels, annotations, or lifecycle afterward. This synthetic API exercise is not a production sender implementation; the [official API documentation](https://prometheus.io/docs/alerting/latest/alerts_api/) recommends Prometheus alerting rules for normal use and describes client resend expectations.

For each group, the checker requires at least three notifications, giving at least two successive gaps. It verifies stable labels, annotations, fingerprint, group key, and one firing member. Each receive gap must fall within one second of the expected eight- or twelve-second spacing. That narrow tolerance is a regression fixture for this local setup, not a universal timing SLA.

UTC timestamps make captures readable. Monotonic readings measure elapsed time within this process; do not compare them across runs or interpret them as calendar timestamps.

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
group_seconds = 4
intended = {"seven": 7, "eleven": 11}
configured = dict(intended)
if "--fast-seven" in sys.argv:
    configured["seven"] = 3
Path("alertmanager.yml").write_text(f'''route:
  receiver: capture
  group_by: [alertname, scope]
  group_wait: 1s
  group_interval: {group_seconds}s
  routes:
  - matchers: ['scope="seven"']
    repeat_interval: {configured["seven"]}s
  - matchers: ['scope="eleven"']
    repeat_interval: {configured["eleven"]}s
receivers:
- name: capture
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/notify'
    send_resolved: false
''')
subprocess.run(["./amtool", "check-config", "alertmanager.yml"], check=True)
started = now() - timedelta(seconds=1)
ends = now() + timedelta(minutes=5)
alerts = [{"labels": {"alertname": "RepeatRoundingProbe", "scope": scope},
           "annotations": {"summary": "Unchanged synthetic alert"},
           "startsAt": stamp(started), "endsAt": stamp(ends)} for scope in intended]
(evidence / "submission.json").write_text(json.dumps(alerts, indent=2) + "\n")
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

def captures(scope):
    with lock:
        return [event for event in events if event["body"]["groupLabels"].get("scope") == scope]

def verify(scope):
    observed = captures(scope)
    if not observed:
        return []
    expected_labels = {"alertname": "RepeatRoundingProbe", "scope": scope}
    first = observed[0]["body"]
    fingerprints = set()
    for event in observed:
        body = event["body"]
        if body["status"] != "firing" or len(body["alerts"]) != 1:
            raise RuntimeError("Unexpected lifecycle or group membership change")
        alert = body["alerts"][0]
        if alert["labels"] != expected_labels or alert["annotations"] != alerts[0]["annotations"]:
            raise RuntimeError("Alert content changed during timing test")
        if body["groupKey"] != first["groupKey"]:
            raise RuntimeError("Group key changed during timing test")
        fingerprints.add(alert["fingerprint"])
    if len(fingerprints) != 1:
        raise RuntimeError("Fingerprint changed during timing test")
    expected = ((intended[scope] + group_seconds - 1) // group_seconds) * group_seconds
    gaps = [b["mono"] - a["mono"] for a, b in zip(observed, observed[1:])]
    for gap in gaps:
        if not expected - 1 <= gap <= expected + 1:
            raise RuntimeError(f"FAIL timing {scope}: receive gap outside {expected-1}..{expected+1} seconds")
    return gaps

try:
    process = subprocess.Popen([
        "./alertmanager", "--config.file=alertmanager.yml", "--storage.path=state",
        f"--web.listen-address=127.0.0.1:{port}", "--cluster.listen-address=",
    ], stdout=log, stderr=subprocess.STDOUT)
    wait_for(ready, "readiness")
    request = Request(api + "/api/v2/alerts", data=json.dumps(alerts).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=3) as response:
        if response.status != 200:
            raise RuntimeError(f"Unexpected submission status: {response.status}")
    wait_for(lambda: all(captures(scope) for scope in intended), "both initial notifications")
    print("PASS initial: both groups delivered", flush=True)
    deadline = time.monotonic() + 35
    while not all(len(captures(scope)) >= 3 for scope in intended):
        if process.poll() is not None:
            raise RuntimeError("Alertmanager exited during observation")
        for scope in intended:
            verify(scope)
        if time.monotonic() >= deadline:
            raise RuntimeError("Timeout waiting for at least three notifications per group")
        time.sleep(0.1)
    result = {}
    for scope in intended:
        gaps = verify(scope)
        expected = ((intended[scope] + group_seconds - 1) // group_seconds) * group_seconds
        result[scope] = {"configured_repeat_seconds": configured[scope],
                         "group_interval_seconds": group_seconds,
                         "expected_grid_seconds": expected,
                         "receive_gaps_seconds": [round(gap, 6) for gap in gaps],
                         "notifications_observed": len(captures(scope))}
        print(f"PASS {scope}: expected grid {expected}s; measured gaps {result[scope]['receive_gaps_seconds']}", flush=True)
    (evidence / "result.json").write_text(json.dumps(result, indent=2) + "\n")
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

The script refuses to overwrite an evidence directory. Use a fresh workspace and state directory for every rerun. A successful run prints initial delivery plus one PASS line for each fixture and writes `evidence/result.json` with the actual gaps and capture counts.

The faster group may have an extra capture by the time the slower group reaches three; the checker validates every captured successive gap. It stops after this short sample and makes no claim about an indefinite cadence.

A rare local port collision fails readiness; inspect `evidence/alertmanager.log` and retry in a new workspace. The `finally` block stops the owned process and closes the webhook after normal completion or a handled exception. If forcibly killed, inspect and stop any remaining owned lab child before cleanup.

## 4. Inspect configuration and measured evidence

```bash
cat alertmanager.yml
cat evidence/result.json
python3 - <<'PYTHON'
import json
from pathlib import Path
for line in Path("evidence/notifications.jsonl").read_text().splitlines():
    event = json.loads(line)
    body = event["body"]
    print(event["at"], body["groupLabels"]["scope"], body["groupKey"],
          [(a["fingerprint"], a["status"]) for a in body["alerts"]])
PYTHON
```

Read `configured_repeat_seconds`, `group_interval_seconds`, `expected_grid_seconds`, and `receive_gaps_seconds` together. The result file contains measured data, not a hard-coded success example. During local preparation, the gaps were near eight seconds for `seven` and twelve seconds for `eleven`.

A capture's timestamp is when the local handler received it. It is not the sender's internal successful-notification timestamp, and it says nothing about a remote provider's delivery latency. Do not demand exactly `8.000000` or `12.000000` seconds.

The script intentionally uses non-multiple values to make the behavior visible. For a real policy, choose compatible values deliberately and verify the result rather than treating an irregular value as a precise delivery deadline.

## 5. Prove the timing assertions detect a faster policy

The lab-only switch changes `seven` to a three-second repeat while leaving the intended expected spacing at eight seconds. With four-second group processing, the resulting notifications should be too fast for the seven-to-nine-second acceptance band.

Keep the correct evidence intact by running the mutation in another directory:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --fast-seven > regression.log 2>&1; then
    echo 'FAIL: faster repeat escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL timing seven: receive gap outside 7..9 seconds' \
    regression.log
)
```

Configuration validation still passes. The negative control confirms that successful syntax validation does not establish the intended notification cadence. The exact error check rejects an unrelated startup or download error as proof.

Inspect the negative configuration and capture to see the changed policy and actual gap. The original script is unchanged. To verify the correction again, copy it and the binaries into a fresh directory and run without the switch.

## 6. Review real timing changes as a policy

Check the effective route settings, including inheritance. The root route's repeat interval may not be the one governing a particular child. Group processing also affects notification opportunities after membership or lifecycle changes, so tuning it has consequences beyond ordinary repeats.

For a real change:

1. Preserve the current complete configuration and record the intended receiver cadence.
2. Validate the candidate with the matching amtool. Test at isolated destinations with stable alerts, then test membership changes, recoveries, suppression, and delivery failures separately.
3. Inspect actual receive times and payloads. Include host load and provider behavior in acceptance criteria instead of copying the tight local tolerance as a production guarantee.
4. Roll out through the normal reviewed change process and verify synthetic delivery afterward. If acceptance fails, restore the prior complete configuration through the same validated procedure and check again. This lab performs no production reload.

Do not lower all timers just to make a test finish quickly on a live receiver. The short values here belong only to the disposable process.

## Troubleshooting and cleanup

| Symptom | Investigate |
|---|---|
| Repeat is later than its raw configured value | Compare the repeat interval with group-processing opportunities and effective route inheritance. |
| Measured gap is outside the expected band | Inspect processing load, log errors, retries, configured values, and unexpected payload changes. |
| New payload members appear | The unchanged-group assumption no longer holds; analyze membership notifications separately. |
| No repeated notification arrives | Verify the alert is still firing, suppression state, receiver health, repeat policy, and process log. |
| Local test passes but provider delivery differs | Separate local send/capture evidence from external provider latency and acceptance. |

No production service or configuration was changed. Keep the workspace for review, or inspect its exact path and remove the disposable evidence and state after its processes have stopped:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deletion.
rm -r -- "$lab_dir"
```

## Official references

Reviewed November 30, 2026. Current docs may include behavior added after the historical baseline; pinned implementation/schema links establish this lab's fields and mechanism.

- [Alertmanager grouping, repeat checks, and interval rounding](https://prometheus.io/docs/alerting/latest/configuration/).
- [Alerts API and client expectations](https://prometheus.io/docs/alerting/latest/alerts_api/).
- [Alertmanager 0.28.1 notification deduplication](https://github.com/prometheus/alertmanager/blob/v0.28.1/notify/notify.go).
- [Alertmanager 0.28.1 dispatcher and group timer](https://github.com/prometheus/alertmanager/blob/v0.28.1/dispatch/dispatch.go).
- [Pinned 0.28.1 API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official Alertmanager 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: measure recovery-notification delay when the group interval is long.
