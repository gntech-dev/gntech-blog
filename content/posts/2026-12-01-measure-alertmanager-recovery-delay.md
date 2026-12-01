---
title: "Measure Alertmanager Recovery Delay Before Tuning Group Intervals"
description: "Compare recovery delivery on two- and twelve-second group intervals using an isolated Alertmanager webhook lab, measured evidence, and an early-delivery regression control."
date: 2026-12-01T05:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager recovery delay, group_interval, send_resolved, resolved notification timing]
summary: "Measure the time between an explicit alert resolution and its webhook recovery notification, and see why a longer group interval changes that wait."
cover:
  image: "/images/posts/alertmanager-recovery-delay/featured.webp"
  alt: "A green notification envelope beside a brass clock, compact server, and laptop on a warmly lit desk overlooking a mountain lake at dusk."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

The service is healthy again, but the recovery message has not arrived. Before blaming the webhook, check the group interval. Alertmanager processes changes to an existing alert group on a recurring schedule; a recovery just after one opportunity can wait for the next.

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) measures that delay in a disposable local process. Two synthetic alerts follow routes with two- and twelve-second group intervals. Both receive the same explicit resolution, and both have a one-hour repeat interval. A webhook records when their firing and recovery messages actually arrive.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Official current configuration/API documentation and pinned notification/dispatch implementation and API schema reviewed December 1, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed configuration validation, lifecycle/identity checks, and measured recovery-delay assertions. A shortened long-route interval triggered the expected quiet-guard failure. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat the drill on the release selected for deployment. |
| Not exercised | No production host, Prometheus rule evaluation, external paging, retries, reload, restart, replica, or exact delivery-time guarantee. |

## 1. Separate three different clocks

| Setting or event | What it means here |
|---|---|
| `group_wait: 1s` | Initial wait before the first notification for a newly created group. |
| `group_interval` | Recurring processing opportunities for changes to an existing group, including recovery. |
| `repeat_interval: 1h` | Repeat policy for an unchanged group; it does not require a recovery to wait an hour. |
| Explicit resolution submission | Our sender updates the same alert with an end time in the recent past. This is the start of our measured delay. |
| Webhook receive time | The local capture handler sees a message. It includes local processing/transport delay and is not an internal scheduling timestamp. |

The [current configuration reference](https://prometheus.io/docs/alerting/latest/configuration/) describes recurring group checks for new and resolved alerts. The [pinned dispatcher](https://github.com/prometheus/alertmanager/blob/v0.28.1/dispatch/dispatch.go) resets the group timer, and the [pinned notification logic](https://github.com/prometheus/alertmanager/blob/v0.28.1/notify/notify.go) handles lifecycle changes separately from unchanged repeats. The generic webhook also needs `send_resolved: true` for recovery delivery.

![Idealized timeline with a first firing notification at zero, resolution at one second, short-route recovery at two seconds, and long-route recovery at twelve seconds.](/images/posts/alertmanager-recovery-delay/recovery-timeline.svg)

*Illustrative timer model, not captured data. Zero is the first firing notification. The two groups' actual first messages need not arrive at the same instant.*

This is a periodic schedule, not a fresh twelve-second countdown from each resolution. Resolving close to the next opportunity can produce a shorter delay. We deliberately resolve soon after initial delivery to expose the difference. Silences, inhibition, failed sends, provider processing, and host load need separate tests.

## 2. Prepare an isolated workspace

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow about twenty seconds for the correct test and negative control, plus downloads. Run the blocks in one Bash session. No root access or credentials are required.

Download the official lab binaries and verify their archive against the release checksum file before extraction. This establishes byte integrity against that file, not independent signature verification.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-recovery-delay-XXXXXX)"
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

Keep the checksum and version output with your evidence. Use a reviewed current release for production and rerun this lab there; the historical pin only makes this example reproducible.

## 3. Measure recovery with unchanged identity

The script creates the complete configuration and validates it with the matching `amtool`. It starts its own loopback-only Alertmanager and webhook, disables clustering, and submits one alert per `scope`. Grouping by `alertname` and `scope` keeps their timing independent.

After both initial messages arrive, it waits one second and submits both resolutions. Labels, annotations, and start times remain unchanged; only `endsAt` changes. This tests notification scheduling after an explicit resolution, not how quickly Prometheus detects a healthy service. The [Alerts API documentation](https://prometheus.io/docs/alerting/latest/alerts_api/) recommends Prometheus alerting rules for normal operation and describes resend expectations. This short isolated sender is not a production client implementation.

The checker requires short-route recovery within five seconds, a six-second quiet guard for the long route, and long-route recovery eight to thirteen seconds after submission begins. These are deliberately broad local regression bands around this fixture's expected phase. They are not delivery SLAs.

UTC timestamps make evidence readable. Monotonic readings measure elapsed time inside this process. Timestamp identity checks compare actual instants, so harmless RFC3339 trailing-zero formatting does not cause a failure.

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
evidence = Path('evidence')
evidence.mkdir()
events = []
lock = threading.Lock()

def now():
    return datetime.now(UTC)

def stamp(value):
    return value.isoformat().replace('+00:00', 'Z')

class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        event = {'at': stamp(now()), 'mono': time.monotonic(), 'body': body}
        with lock:
            events.append(event)
            with (evidence / 'notifications.jsonl').open('a') as output:
                output.write(json.dumps(event) + '\n')
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass

hook = ThreadingHTTPServer(('127.0.0.1', 0), Hook)
threading.Thread(target=hook.serve_forever, daemon=True).start()
with socket.socket() as reservation:
    reservation.bind(('127.0.0.1', 0))
    port = reservation.getsockname()[1]
api = f'http://127.0.0.1:{port}'
long_interval = 2 if '--short-long' in sys.argv else 12
Path('alertmanager.yml').write_text(f'''route:
  receiver: capture
  group_by: [alertname, scope]
  group_wait: 1s
  group_interval: 2s
  repeat_interval: 1h
  routes:
  - matchers: ['scope="long"']
    group_interval: {long_interval}s
receivers:
- name: capture
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/notify'
    send_resolved: true
''')
subprocess.run(['./amtool', 'check-config', 'alertmanager.yml'], check=True)
started = now() - timedelta(seconds=1)
alerts = [{'labels': {'alertname': 'RecoveryDelayProbe', 'scope': scope},
           'annotations': {'summary': 'Synthetic recovery timing test'},
           'startsAt': stamp(started),
           'endsAt': stamp(now() + timedelta(minutes=5))}
          for scope in ('short', 'long')]
log = (evidence / 'alertmanager.log').open('w')
process = None

def wait_for(test, description, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('Alertmanager exited; inspect its log')
        if test():
            return
        time.sleep(0.05)
    raise RuntimeError(f'Timeout: {description}')

def ready():
    try:
        with urlopen(api + '/-/ready', timeout=1) as response:
            return response.status == 200
    except OSError:
        return False

def captures(scope, status):
    with lock:
        return [event for event in events
                if event['body']['groupLabels'].get('scope') == scope
                and event['body']['status'] == status]

def submit(payload, name):
    (evidence / name).write_text(json.dumps(payload, indent=2) + '\n')
    request = Request(api + '/api/v2/alerts', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=3) as response:
        if response.status != 200:
            raise RuntimeError(f'Unexpected submission status: {response.status}')

def verify_pair(scope):
    firing = captures(scope, 'firing')
    resolved = captures(scope, 'resolved')
    if len(firing) != 1 or len(resolved) != 1:
        raise RuntimeError(f'Expected exactly one firing and recovery for {scope}')
    first, last = firing[0]['body'], resolved[0]['body']
    if first['groupKey'] != last['groupKey']:
        raise RuntimeError('Recovery changed group key')
    for body, status in ((first, 'firing'), (last, 'resolved')):
        if len(body['alerts']) != 1 or body['alerts'][0]['status'] != status:
            raise RuntimeError('Unexpected membership or alert status')
        alert = body['alerts'][0]
        expected = next(a for a in alerts if a['labels']['scope'] == scope)
        if any(alert[key] != expected[key] for key in ('labels', 'annotations')):
            raise RuntimeError('Recovery changed the original alert identity/content')
        if datetime.fromisoformat(alert['startsAt'].replace('Z', '+00:00')) != started:
            raise RuntimeError('Recovery changed start time')
    if first['alerts'][0]['fingerprint'] != last['alerts'][0]['fingerprint']:
        raise RuntimeError('Recovery changed fingerprint')
    if datetime.fromisoformat(last['alerts'][0]['endsAt'].replace('Z', '+00:00')) != datetime.fromisoformat(resolution_end.replace('Z', '+00:00')):
        raise RuntimeError('Recovery end time differs from explicit resolution')
    return firing[0], resolved[0]

try:
    process = subprocess.Popen([
        './alertmanager', '--config.file=alertmanager.yml', '--storage.path=state',
        f'--web.listen-address=127.0.0.1:{port}', '--cluster.listen-address=',
    ], stdout=log, stderr=subprocess.STDOUT)
    wait_for(ready, 'readiness')
    submit(alerts, 'firing-submission.json')
    wait_for(lambda: all(captures(s, 'firing') for s in ('short', 'long')),
             'both initial firing notifications')
    print('PASS initial: both firing notifications captured', flush=True)
    time.sleep(1)
    resolution_end = stamp(now() - timedelta(milliseconds=100))
    resolved_alerts = [{**alert, 'endsAt': resolution_end} for alert in alerts]
    resolution = {'at': stamp(now()), 'mono': time.monotonic(),
                  'endsAt': resolution_end}
    (evidence / 'resolution-clock.json').write_text(json.dumps(resolution, indent=2) + '\n')
    submit(resolved_alerts, 'resolved-submission.json')
    wait_for(lambda: bool(captures('short', 'resolved')), 'short-route recovery', seconds=5)
    print('PASS short: recovery arrived within five seconds of submission start', flush=True)
    guard_end = resolution['mono'] + 6
    while time.monotonic() < guard_end:
        if process.poll() is not None:
            raise RuntimeError('Alertmanager exited during quiet guard')
        if captures('long', 'resolved'):
            raise RuntimeError('FAIL timing long: recovery arrived during six-second quiet guard')
        time.sleep(0.05)
    wait_for(lambda: bool(captures('long', 'resolved')), 'long-route recovery', seconds=9)
    result = {'resolution_submission_started_at': resolution['at'], 'routes': {}}
    for scope in ('short', 'long'):
        firing, resolved = verify_pair(scope)
        lag = resolved['mono'] - resolution['mono']
        gap = resolved['mono'] - firing['mono']
        low, high = (0, 5) if scope == 'short' else (8, 13)
        if not low <= lag <= high:
            raise RuntimeError(f'FAIL timing {scope}: recovery lag outside {low}..{high} seconds')
        result['routes'][scope] = {'configured_group_interval_seconds': 2 if scope == 'short' else long_interval,
                                  'repeat_interval_seconds': 3600,
                                  'firing_to_recovery_receive_seconds': round(gap, 6),
                                  'resolution_to_recovery_receive_seconds': round(lag, 6),
                                  'fingerprint': resolved['body']['alerts'][0]['fingerprint']}
        print(f'PASS {scope}: resolution-to-receive {lag:.6f}s; firing-to-recovery {gap:.6f}s', flush=True)
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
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

Each run refuses to overwrite its evidence directory. Start from a fresh workspace and state for a rerun. The script stops its child process and closes the webhook after normal completion or a handled exception. If forcibly killed, inspect and stop any remaining owned lab child before deleting the workspace.

There is a small port-allocation race between reserving the Alertmanager port and starting it. A collision fails readiness; inspect the process log and retry in a fresh directory.

## 4. Read the measured result and lifecycle evidence

```bash
cat alertmanager.yml
cat evidence/result.json
cat evidence/resolution-clock.json
python3 - <<'PYTHON'
import json
from pathlib import Path
for line in Path('evidence/notifications.jsonl').read_text().splitlines():
    event = json.loads(line)
    body = event['body']
    print(event['at'], body['groupLabels']['scope'], body['status'],
          body['groupKey'],
          [(a['fingerprint'], a['status'], a['endsAt']) for a in body['alerts']])
PYTHON
```

The result records two intervals: first firing receipt to recovery receipt, and resolution submission start to recovery receipt. Read them together. A recovery around twelve seconds after the first message can be only about eleven seconds after our deliberately delayed submission.

During local preparation on December 1, the short route recovered **0.952328 seconds** after resolution submission began; the long route recovered **10.953626 seconds** afterward. Their firing-to-recovery receive gaps were **2.000751** and **12.001485 seconds**. These are captured local observations, not predicted output or production results. Your result file records your own timings.

The code verifies exactly one firing and one resolved message per group within this observation, one member in each payload, and preserved group key, labels, annotations, start time, and fingerprint. The recovery end time must match the explicit resolution. These checks help prevent an unrelated new alert from being mistaken for recovery.

Both routes recover long before their one-hour repeat setting. That is evidence for this lifecycle transition in this isolated run; it does not establish indefinite or exactly-once delivery. The process stops after both recoveries, so later messages are outside its observation.

## 5. Prove the quiet guard catches the wrong interval

The lab-only `--short-long` switch changes the long route to a two-second group interval. It leaves the intended six-second quiet requirement intact. Run it in another directory so the correct evidence remains available:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --short-long > regression.log 2>&1; then
    echo 'FAIL: shortened interval escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL timing long: recovery arrived during six-second quiet guard' \
    regression.log
)
```

Configuration validation still passes, but the intended timing policy fails. Checking the specific error prevents an unrelated startup or download failure from counting as a successful negative control. Inspect its configuration and captures to confirm what changed.

To verify the correction again, copy the original script and both binaries into a fresh directory and run without the switch. Nothing in the negative control edits the original fixture or a production configuration.

## 6. Tune the whole notification policy

A longer group interval can reduce notification churn, but it also changes how quickly existing groups report new members and recoveries. Decide whether that wait is acceptable for the receiver's workflow before rollout. A rule becoming healthy, Alertmanager receiving its resolution, a webhook accepting a payload, and an external incident closing are different milestones.

For a real change, preserve the complete known-good configuration and record the effective inherited route values. Validate the candidate with the matching `amtool`, test isolated destinations, and measure recovery at several phases of the group cycle. Include external provider latency, suppression, failed sends, and sustained host load in acceptance testing.

Apply through the normal reviewed change procedure and verify a synthetic firing/recovery pair afterward. If acceptance fails, restore the previous complete configuration through the same validated procedure and repeat the pair. This lab does not perform a live reload or alter production timers.

## Troubleshooting and cleanup

| Observation | Check next |
|---|---|
| Firing arrives but recovery does not | Confirm matching labels/start time, a past end time, effective `send_resolved`, suppression state, and receiver logs. |
| Recovery waits while the webhook is healthy | Compare submission time with the next group-processing opportunity, not only the repeat setting. |
| Short and long routes recover together | Inspect effective child-route intervals and whether the alert groups stayed separate. |
| Tight timing assertions fail on a busy host | Inspect captured times and logs; distinguish a scheduling/load issue from a policy change before adjusting acceptance bands. |
| The local capture succeeds but an incident stays open | Test the provider's recovery mapping and incident correlation separately. |

No production service was changed. Preserve the workspace for review, or inspect its exact path and remove the disposable files after the owned processes have stopped:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deletion.
rm -r -- "$lab_dir"
```

## Official references

Reviewed December 1, 2026. Current docs may describe changes after the historical baseline; pinned implementation/schema links establish this lab's mechanism and fields.

- [Alertmanager group timers and webhook recovery configuration](https://prometheus.io/docs/alerting/latest/configuration/).
- [Alerts API and client resend expectations](https://prometheus.io/docs/alerting/latest/alerts_api/).
- [Pinned 0.28.1 group dispatcher](https://github.com/prometheus/alertmanager/blob/v0.28.1/dispatch/dispatch.go).
- [Pinned 0.28.1 notification update logic](https://github.com/prometheus/alertmanager/blob/v0.28.1/notify/notify.go).
- [Pinned 0.28.1 API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: test a short-lived alert that resolves before the initial group wait expires.
