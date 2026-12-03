---
title: "Test How API Refreshes Extend an Alert's Fallback Deadline"
description: "Resubmit an unchanged Alertmanager API alert without endsAt, verify its fallback deadline advances, and observe expiry after refresh stops alongside an unrefreshed control."
date: 2026-12-03T05:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager API refresh, resolve_timeout, endsAt, sender heartbeat]
summary: "A disposable webhook lab measures deadline extension from one refresh, preserves alert identity, and catches a missed update before trusting expiry behavior."
cover:
  image: "/images/posts/alertmanager-fallback-refresh/featured.webp"
  alt: "A glowing blue notification envelope and brass hourglass beside a homelab server, with a curved blue renewal arc and a mountain lake at dawn beyond the desk."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

An alert without an explicit end time stays alive only while its sender keeps its fallback lifetime current. Resending it can move the deadline forward without creating a new incident or another immediate firing message. When updates stop, its eventual recovery can mean the lifetime expired rather than that the underlying service became healthy.

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) tests one refresh in an isolated Alertmanager process. Two groups start together under a six-second resolve timeout. One receives no more updates; the other receives the same alert payload once near three seconds. We record the changed deadline, continued active state, and eventual expiry after that update.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Current official configuration/API documentation and pinned API implementation/schema reviewed December 3, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed configuration validation, API deadline/identity checks, an eight-second extension guard, and both firing/recovery pairs. Skipping the refresh triggered the intended early-recovery failure. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat on the selected deployment version. |
| Not exercised | No production sender, Prometheus rule evaluation, external paging, continuous refresh loop, refresh after expiry, retry failure, reload, restart, or replica. |

## 1. Refresh the lifetime without changing the alert

The [Alerts API documentation](https://prometheus.io/docs/alerting/latest/alerts_api/) describes resending firing alerts and explains that an omitted `endsAt` is updated using the current time plus `resolve_timeout`. The [configuration reference](https://prometheus.io/docs/alerting/latest/configuration/) identifies this as a fallback for alerts without end times; normal Prometheus alerts include end times, so this setting does not govern them in the same way.

The [pinned API implementation](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/api.go) assigns that fallback deadline when the decoded end is zero. Here we omit the field entirely. We do not test every empty or malformed representation.

| Group | Initial submission | Later action | Required evidence |
|---|---|---|---|
| `control` | Omit `endsAt` | No refresh | Original deadline remains; expiry produces recovery. |
| `refreshed` | Omit `endsAt` | Resubmit identical labels, annotations, and start near three seconds | Deadline advances; group remains active past the original deadline, then expires after updates stop. |

![Illustrative deadline model: the unrefreshed control retains an expiry near six seconds; a refresh near three seconds moves the other group's expiry from six to nine seconds.](/images/posts/alertmanager-fallback-refresh/deadline-extension.svg)

*Idealized deadline model, not a measured webhook timeline. A deadline is computed from the server's update time; notification arrival is measured separately.*

Both groups share one route, receiver, `group_wait: 1s`, `group_interval: 2s`, `repeat_interval: 1h`, and `send_resolved: true`. Grouping by `alertname` and `scope` makes them independent. The scope label selects no different timing policy.

An unchanged refresh and a repeat notification are separate operations. This short test checks that there is only one firing message per group before recovery; it does not certify indefinite deduplication or repeat cadence.

## 2. Prepare the disposable lab

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow roughly twenty seconds for the correct run and negative control, plus downloads. Run all blocks in one Bash session. No root access, credentials, or public listener are needed.

Download the official historical lab binaries and verify the archive against the release checksum file before extracting it. This checks byte integrity against that file, not an independent publisher signature.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-fallback-refresh-XXXXXX)"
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

Keep checksum and version output with your evidence. Select an approved current production release separately and rerun the assertions there.

## 3. Record one extension and then stop updating

The script writes the complete configuration, validates it, and starts its own loopback-only Alertmanager and webhook. Clustering is disabled. Fresh start times are created after readiness succeeds, and both original deadlines are captured from the active API view.

After both firing messages arrive, it waits until roughly three seconds from submission and resends only the `refreshed` alert. There is still no `endsAt` in that payload. A second snapshot records the resulting deadline and verifies the same fingerprint, labels, and start time. The control's deadline must remain unchanged.

The checker waits for control recovery while rejecting refreshed recovery before the eight-second guard ends. At the guard, only the refreshed alert may remain active. Its deadline must have advanced by two to four seconds and be near the refresh time plus six seconds. The code then makes no more submissions and waits for refreshed expiry and recovery.

These are local regression bands, not delivery SLAs. A recovery notification after expiry is not proof of service health. API timestamps may carry timezone offsets and reduced precision; comparisons use timezone-aware instants, with ten milliseconds allowed for serialization differences. UTC capture timestamps support reading the evidence, and monotonic readings measure elapsed time in this process.

The [official API guidance](https://prometheus.io/docs/alerting/latest/alerts_api/) recommends Prometheus rules for normal monitoring and describes resend obligations. This deliberately bounded one-refresh sender is an experiment, not a production client implementation.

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

def instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))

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
Path('alertmanager.yml').write_text(f'''global:
  resolve_timeout: 6s
route:
  receiver: capture
  group_by: [alertname, scope]
  group_wait: 1s
  group_interval: 2s
  repeat_interval: 1h
receivers:
- name: capture
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/notify'
    send_resolved: true
''')
subprocess.run(['./amtool', 'check-config', 'alertmanager.yml'], check=True)
log = (evidence / 'alertmanager.log').open('w')
process = None

def captures(scope, status=None):
    with lock:
        return [e for e in events if e['body']['groupLabels'].get('scope') == scope
                and (status is None or e['body']['status'] == status)]

def guard_refreshed():
    if captures('refreshed', 'resolved'):
        raise RuntimeError('FAIL refresh: recovered during eight-second extension guard')

def wait_for(test, description, seconds=8, guard=False):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('Alertmanager exited; inspect its log')
        if guard:
            guard_refreshed()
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

def submit(payload, name):
    clock = {'at': stamp(now()), 'mono': time.monotonic()}
    (evidence / name).write_text(json.dumps({'clock': clock, 'alerts': payload}, indent=2) + '\n')
    request = Request(api + '/api/v2/alerts', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=3) as response:
        if response.status != 200:
            raise RuntimeError(f'Unexpected submission status: {response.status}')
    return clock

def snapshot(name):
    with urlopen(api + '/api/v2/alerts', timeout=3) as response:
        body = json.load(response)
    (evidence / name).write_text(json.dumps(body, indent=2) + '\n')
    return {a['labels']['scope']: a for a in body}

def verify_pair(scope, expected_end):
    firing, resolved = captures(scope, 'firing'), captures(scope, 'resolved')
    if len(firing) != 1 or len(resolved) != 1 or len(captures(scope)) != 2:
        raise RuntimeError(f'Unexpected notification counts for {scope}')
    first, last = firing[0]['body'], resolved[0]['body']
    if first['groupKey'] != last['groupKey']:
        raise RuntimeError('Group key changed across recovery')
    for body, status in ((first, 'firing'), (last, 'resolved')):
        if len(body['alerts']) != 1 or body['alerts'][0]['status'] != status:
            raise RuntimeError('Unexpected membership or alert status')
        alert = body['alerts'][0]
        if any(alert[k] != alerts[scope][k] for k in ('labels', 'annotations')):
            raise RuntimeError('Alert content changed')
        if instant(alert['startsAt']) != started or alert['fingerprint'] != fingerprints[scope]:
            raise RuntimeError('Alert identity changed')
    delta = abs((instant(last['alerts'][0]['endsAt']) - expected_end).total_seconds())
    if delta > 0.01:
        raise RuntimeError('Recovery end time differs from recorded deadline')
    return {'first_receive_seconds': round(firing[0]['mono'] - initial['mono'], 6),
            'recovery_receive_seconds': round(resolved[0]['mono'] - initial['mono'], 6)}

try:
    process = subprocess.Popen([
        './alertmanager', '--config.file=alertmanager.yml', '--storage.path=state',
        f'--web.listen-address=127.0.0.1:{port}', '--cluster.listen-address=',
    ], stdout=log, stderr=subprocess.STDOUT)
    wait_for(ready, 'readiness')
    started = now()
    alerts = {s: {'labels': {'alertname': 'FallbackRefreshProbe', 'scope': s},
                  'annotations': {'summary': 'Synthetic fallback refresh test'},
                  'startsAt': stamp(started)} for s in ('control', 'refreshed')}
    initial = submit(list(alerts.values()), 'initial-submission.json')
    active = snapshot('initial-api.json')
    if set(active) != set(alerts) or any(a['status']['state'] != 'active' for a in active.values()):
        raise RuntimeError('Expected both submitted alerts active initially')
    fingerprints = {s: a['fingerprint'] for s, a in active.items()}
    original_ends = {s: instant(a['endsAt']) for s, a in active.items()}
    for end in original_ends.values():
        if not 5 <= (end - instant(initial['at'])).total_seconds() <= 7:
            raise RuntimeError('Initial fallback deadline missed the six-second fixture')
    wait_for(lambda: all(captures(s, 'firing') for s in alerts), 'both firing notifications', seconds=4)
    wait_for(lambda: time.monotonic() >= initial['mono'] + 3, 'three-second refresh phase')
    if '--skip-refresh' in sys.argv:
        refresh = {'at': stamp(now()), 'mono': time.monotonic()}
        (evidence / 'refresh-skipped.json').write_text(json.dumps(refresh, indent=2) + '\n')
    else:
        refresh = submit([alerts['refreshed']], 'refresh-submission.json')
    refresh_elapsed = refresh['mono'] - initial['mono']
    if not 2 <= refresh_elapsed <= 4:
        raise RuntimeError('Refresh missed the intended pre-expiry phase')
    updated = snapshot('after-refresh-api.json')
    if set(updated) != set(alerts):
        raise RuntimeError('Unexpected active groups immediately after refresh phase')
    for scope, alert in updated.items():
        if alert['fingerprint'] != fingerprints[scope] or alert['labels'] != alerts[scope]['labels']:
            raise RuntimeError('API identity changed on refresh')
        if abs((instant(alert['startsAt']) - started).total_seconds()) > 0.01:
            raise RuntimeError('API start time changed on refresh')
    refreshed_end = instant(updated['refreshed']['endsAt'])
    wait_for(lambda: bool(captures('control', 'resolved')), 'unrefreshed control recovery', seconds=9, guard=True)
    wait_for(lambda: time.monotonic() >= initial['mono'] + 8, 'extension guard completion', seconds=5, guard=True)
    guard_refreshed()
    after_guard = snapshot('after-guard-api.json')
    if set(after_guard) != {'refreshed'} or after_guard['refreshed']['status']['state'] != 'active':
        raise RuntimeError('Expected only refreshed alert active after original expiry')
    extension = (refreshed_end - original_ends['refreshed']).total_seconds()
    if not 2 <= extension <= 4:
        raise RuntimeError('Fallback deadline did not advance by the refresh interval')
    if not 5 <= (refreshed_end - instant(refresh['at'])).total_seconds() <= 7:
        raise RuntimeError('Refreshed deadline is not near refresh time plus timeout')
    if abs((instant(updated['control']['endsAt']) - original_ends['control']).total_seconds()) > 0.01:
        raise RuntimeError('Unrefreshed control deadline changed')
    if abs((instant(after_guard['refreshed']['endsAt']) - refreshed_end).total_seconds()) > 0.01:
        raise RuntimeError('Refreshed deadline changed again without submission')
    wait_for(lambda: bool(captures('refreshed', 'resolved')), 'refreshed alert expiry after refresh stops', seconds=6)
    control_result = verify_pair('control', original_ends['control'])
    refreshed_result = verify_pair('refreshed', refreshed_end)
    if not 5 <= control_result['recovery_receive_seconds'] <= 10:
        raise RuntimeError('Control recovery missed local timing band')
    if refreshed_result['recovery_receive_seconds'] <= control_result['recovery_receive_seconds']:
        raise RuntimeError('Refreshed recovery did not arrive later than control')
    result = {'resolve_timeout_seconds': 6,
              'refresh_submission_seconds': round(refresh_elapsed, 6),
              'deadline_extension_seconds': round(extension, 6),
              'original_refreshed_ends_at': stamp(original_ends['refreshed']),
              'updated_refreshed_ends_at': stamp(refreshed_end),
              'groups': {'control': control_result, 'refreshed': refreshed_result}}
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('PASS refresh extension, guard and lifecycle:', json.dumps(result), flush=True)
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

Each run refuses to overwrite its evidence directory. Use fresh state and a new workspace for reruns. The script stops its owned process and closes the capture server after completion or a handled exception. If forcibly killed, inspect and stop any remaining owned child before deleting the lab files.

A rare local port-allocation collision can fail readiness. Inspect `evidence/alertmanager.log` and retry in a new workspace; do not attach the drill to an existing production listener.

## 4. Inspect the deadline change and lifecycle captures

```bash
cat alertmanager.yml
cat evidence/initial-submission.json
cat evidence/refresh-submission.json
cat evidence/after-refresh-api.json
cat evidence/after-guard-api.json
cat evidence/result.json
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

During local preparation on December 3, the refresh began **3.013134 seconds** after initial submission and advanced the API deadline by **3.014000 seconds**. Control recovery reached the webhook at **7.009414 seconds**; refreshed recovery arrived at **11.007500 seconds**. These are actual local observations, not predicted output or deployment outcomes. Your result file records your own values.

Read the old and updated deadlines alongside the submission clocks and both API snapshots. The active view excludes expired alerts; it is not an event archive. A receive gap can exceed the deadline gap because group processing and transport add delay. Do not treat the notification timestamp as the instant the sender last refreshed the alert.

The verifier requires exactly one firing and one recovery for each group during this observation, with one member per payload and unchanged content, start time, fingerprint, and group key. Recovery end times must match the recorded effective deadlines. No extra immediate firing notification is accepted simply because an update was sent.

The process stops after both recoveries. It does not prove exactly-once delivery or continued freshness under a long-running update loop.

## 5. Prove a missed refresh breaks the guard

The lab-only `--skip-refresh` switch records the intended refresh phase but omits the second POST. Both alerts should now expire under their original deadlines. The intended eight-second refreshed-alert guard remains unchanged.

Preserve the correct evidence by running the mutation separately:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --skip-refresh > regression.log 2>&1; then
    echo 'FAIL: missing refresh escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL refresh: recovered during eight-second extension guard' \
    regression.log
)
```

Configuration validation still passes. The specific lifecycle failure shows that a missing update is observable even with unchanged YAML. A generic startup or download error does not count. Inspect `refresh-skipped.json`, the API snapshot, and the early recovery capture to confirm the cause.

To verify the correction again, copy the unchanged script and binaries into a new directory and run without the switch. The mutation changes no production sender or configuration.

## 6. Monitor sender freshness separately from target recovery

If a custom client uses fallback lifetimes, decide how its update interval tolerates scheduling jitter, transport delay, and retries. Test the actual version and sender under interruption. These short demonstration values are not production recommendations.

Preserve true labels and start times when refreshing the same ongoing alert. Changing labels can create another identity; repeatedly inventing a new start time can distort the incident history. Use the documented resend contract and prefer Prometheus rules for ordinary monitoring.

Keep separate evidence for the sender's last successful update and the target's health. A target can remain broken while its alert expires because the sender stopped. This guide tests that lifecycle boundary; it does not deploy a sender-health monitor or exercise external incident correlation.

Before a real change, preserve the complete known-good configuration and sender payload schema. Validate and test at isolated destinations, apply through the reviewed change process, and inspect the observed lifecycle. If acceptance fails, restore the prior complete configuration and sender behavior through the same validated procedure and retest. This lab performs no live reload.

## Troubleshooting and cleanup

| Observation | Investigate |
|---|---|
| Deadline does not move | Inspect whether the second POST actually reached the API and still omitted `endsAt`. |
| A second alert appears | Compare labels, fingerprint, and active API membership before and after refresh. |
| Control deadline advances too | Check whether the sender accidentally resubmitted both alerts. |
| Recovery arrives despite a healthy target | Inspect the last update, effective deadline, and sender health before interpreting it as target recovery. |
| Receive times differ from the deadline model | Separate expiry, group-processing opportunities, load, failed sends, and receiver latency. |

No production service was changed. Preserve the workspace for review, or inspect its exact path and remove the disposable evidence and state after the owned processes stop:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deletion.
rm -r -- "$lab_dir"
```

## Official references

Reviewed December 3, 2026. Current docs may include changes beyond the historical baseline; pinned implementation/schema links establish this lab's fields and deadline assignment.

- [Alerts API refresh behavior and client expectations](https://prometheus.io/docs/alerting/latest/alerts_api/).
- [Alertmanager resolve timeout and notification configuration](https://prometheus.io/docs/alerting/latest/configuration/).
- [Pinned 0.28.1 API fallback assignment and active filtering](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/api.go).
- [Pinned 0.28.1 API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official Alertmanager 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: test a late refresh after fallback expiry and inspect the resulting firing lifecycle.
