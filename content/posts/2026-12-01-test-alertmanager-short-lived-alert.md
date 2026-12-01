---
title: "Test an Alert That Resolves Before Alertmanager's Initial Wait"
description: "Prove that a short-lived alert can remain quiet through group_wait while control alerts demonstrate working firing and recovery delivery in an isolated webhook lab."
date: 2026-12-01T17:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager group_wait, short-lived alert, initial notification wait, flapping alert]
summary: "A disposable runtime lab checks bounded silence for an early resolution, verifies two delivery controls, and catches a group-wait regression."
cover:
  image: "/images/posts/alertmanager-short-lived/featured.webp"
  alt: "A glass hourglass, amber warning beacon, and unopened envelope beside a compact homelab server and laptop overlooking a mountain lake at dusk."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

An alert can fire and recover without producing a notification. Alertmanager's initial group wait gives related alerts time to arrive before the first message. A brief alert that resolves during that wait can disappear from the active view without ever paging the receiver.

A quiet webhook alone is weak evidence: its server could be broken. This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) tests one early resolution alongside two controls. A fast route proves the capture path works, and a longer-lived alert on the main route proves that route can deliver both firing and recovery.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Official current configuration/API documentation and pinned dispatcher, notification logic, and API schema reviewed December 1, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed configuration validation, API-state checks, both control lifecycles, identity checks, and the bounded quiet observation. Shortening the main route's wait triggered the intended notification failure. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat on the release selected for deployment. |
| Not exercised | No production alert, Prometheus rule evaluation, external paging, retries, reload, restart, replica, or indefinite absence/delivery guarantee. |

## 1. Make silence an observable result

The [current configuration reference](https://prometheus.io/docs/alerting/latest/configuration/) describes the initial group wait and states that an alert resolving before it expires does not produce a notification. The [pinned dispatcher](https://github.com/prometheus/alertmanager/blob/v0.28.1/dispatch/dispatch.go) starts the initial timer; the [pinned notification stage](https://github.com/prometheus/alertmanager/blob/v0.28.1/notify/notify.go) avoids sending an initial group containing only resolved alerts.

Our three alerts have distinct `scope` labels and separate groups:

| Scope | Initial wait | What the sender does | Required observation |
|---|---|---|---|
| `short` | 10 seconds | Resolve near two seconds after submission | No webhook message throughout the bounded observation. |
| `control` | 1 second | Resolve alongside `short` | Firing and resolved messages reach the shared webhook. |
| `survivor` | 10 seconds | Remain firing until its first message, then resolve | Firing and resolved messages prove the main route works. |

All groups use `group_interval: 2s`, `repeat_interval: 1h`, the same receiver, and `send_resolved: true`. Grouping by both `alertname` and `scope` keeps a survivor from changing the early-resolved alert's group history.

![Idealized three-group timeline: control delivers before its early resolution; the short group resolves before the ten-second initial wait and stays quiet; the survivor delivers around ten seconds and then recovers.](/images/posts/alertmanager-short-lived/initial-wait.svg)

*Illustrative model, not captured data. Times are relative to the initial submission; transport and processing add delay. Observation continues for at least fourteen seconds.*

`send_resolved: true` permits recovery messages; it does not require a recovery-only first message for every alert. A notification stream is not a complete event ledger. Preserve rule state and logs separately when you need evidence of brief failures.

## 2. Prepare a disposable process

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow roughly twenty seconds for the correct run and negative control, plus downloads. Run the blocks in one Bash session. No root access, credentials, or public listener are needed.

Download the official binaries and verify the archive against the release checksum file before extraction. This checks byte integrity against that file, not an independent publisher signature.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-short-lived-XXXXXX)"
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

Keep checksum and version output with your evidence. The historical pin is a reproducible lab baseline; select and validate an approved current release for production.

## 3. Run the three-group test

The script writes the complete configuration, validates it, and starts its own Alertmanager and webhook on loopback. Clustering is disabled. A single API submission creates all three synthetic alerts with fresh start times and future end times.

Fresh start times matter: the pinned dispatcher can flush an older alert immediately when its start time plus group wait is already in the past. Do not backdate these fixtures or reuse an old submission file and expect the same initial timing.

After the control's firing message, the sender resolves `short` and `control` near the two-second phase. It records all three initially active and then only `survivor` in the active API view. That view is not an archive of resolved alerts. The script next waits for the survivor's first notification, resolves it, and checks its recovery. It continues checking `short` for the full bounded window.

The [Alerts API documentation](https://prometheus.io/docs/alerting/latest/alerts_api/) recommends Prometheus alerting rules for normal operation and explains sender resend expectations. This short single-process exercise is not a production sender. It measures notification behavior after explicit API updates, not Prometheus detection time.

Each successful control pair must contain one member with unchanged labels, annotations, start time, fingerprint, and group key. Its recovery end time must match the explicit resolution. UTC timestamps make evidence readable; monotonic readings measure elapsed time within this process. The short fixture windows are regression bounds, not timing SLAs.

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
configured_wait = 1 if '--short-wait' in sys.argv else 10
Path('alertmanager.yml').write_text(f'''route:
  receiver: capture
  group_by: [alertname, scope]
  group_wait: {configured_wait}s
  group_interval: 2s
  repeat_interval: 1h
  routes:
  - matchers: ['scope="control"']
    group_wait: 1s
receivers:
- name: capture
  webhook_configs:
  - url: 'http://127.0.0.1:{hook.server_port}/notify'
    send_resolved: true
''')
subprocess.run(['./amtool', 'check-config', 'alertmanager.yml'], check=True)
started = now()
alerts = {scope: {'labels': {'alertname': 'InitialWaitProbe', 'scope': scope},
                  'annotations': {'summary': 'Synthetic initial-wait test'},
                  'startsAt': stamp(started),
                  'endsAt': stamp(now() + timedelta(minutes=5))}
          for scope in ('short', 'survivor', 'control')}
log = (evidence / 'alertmanager.log').open('w')
process = None

def captures(scope, status=None):
    with lock:
        return [event for event in events
                if event['body']['groupLabels'].get('scope') == scope
                and (status is None or event['body']['status'] == status)]

def assert_quiet():
    if captures('short'):
        raise RuntimeError('FAIL quiet short: received a notification during observation')

def wait_for(test, description, seconds=8, quiet=True):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('Alertmanager exited; inspect its log')
        if quiet:
            assert_quiet()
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
    (evidence / (name + '.json')).write_text(json.dumps({'clock': clock, 'alerts': payload}, indent=2) + '\n')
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
    return {a['labels'].get('scope'): a for a in body}

def verify_pair(scope, end):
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
            raise RuntimeError('Unexpected alert content')
        if instant(alert['startsAt']) != started or alert['fingerprint'] != fingerprints[scope]:
            raise RuntimeError('Alert identity changed')
    if instant(last['alerts'][0]['endsAt']) != instant(end):
        raise RuntimeError('Recovery end time differs from submission')
    return {'first_receive_seconds': round(firing[0]['mono'] - initial['mono'], 6),
            'recovery_receive_seconds': round(resolved[0]['mono'] - initial['mono'], 6)}

try:
    process = subprocess.Popen([
        './alertmanager', '--config.file=alertmanager.yml', '--storage.path=state',
        f'--web.listen-address=127.0.0.1:{port}', '--cluster.listen-address=',
    ], stdout=log, stderr=subprocess.STDOUT)
    wait_for(ready, 'readiness', quiet=False)
    initial = submit(list(alerts.values()), 'initial-submission')
    active = snapshot('initial-api.json')
    if set(active) != set(alerts) or any(a['status']['state'] != 'active' for a in active.values()):
        raise RuntimeError('All three submitted alerts must be active initially')
    fingerprints = {scope: a['fingerprint'] for scope, a in active.items()}
    wait_for(lambda: bool(captures('control', 'firing')), 'control firing', seconds=4, quiet=False)
    wait_for(lambda: time.monotonic() >= initial['mono'] + 2, 'two-second resolution phase', quiet=False)
    assert_quiet()
    early_end = stamp(now() - timedelta(milliseconds=100))
    early = submit([{**alerts[s], 'endsAt': early_end} for s in ('short', 'control')], 'early-resolution')
    if not 1.5 <= early['mono'] - initial['mono'] <= 4:
        raise RuntimeError('Resolution missed the intended early phase')
    active_after = snapshot('after-early-resolution-api.json')
    if set(active_after) != {'survivor'}:
        raise RuntimeError('Expected only survivor in active API view after early resolution')
    print('PASS API: all three initially active; only survivor remains after early resolution', flush=True)
    wait_for(lambda: bool(captures('control', 'resolved')), 'control recovery', seconds=4)
    wait_for(lambda: bool(captures('survivor', 'firing')), 'survivor initial delivery', seconds=11)
    survivor_first = captures('survivor', 'firing')[0]
    if not 9 <= survivor_first['mono'] - initial['mono'] <= 13:
        raise RuntimeError('Survivor did not follow the intended initial wait')
    survivor_end = stamp(now() - timedelta(milliseconds=100))
    submit([{**alerts['survivor'], 'endsAt': survivor_end}], 'survivor-resolution')
    wait_for(lambda: bool(captures('survivor', 'resolved')), 'survivor recovery', seconds=4)
    wait_for(lambda: time.monotonic() >= initial['mono'] + 14, 'bounded quiet window', seconds=5)
    assert_quiet()
    result = {'configured_group_wait_seconds': configured_wait,
              'early_resolution_seconds': round(early['mono'] - initial['mono'], 6),
              'observed_seconds': round(time.monotonic() - initial['mono'], 6),
              'short_notifications': len(captures('short')),
              'control': verify_pair('control', early_end),
              'survivor': verify_pair('survivor', survivor_end)}
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('PASS timing and identity:', json.dumps(result), flush=True)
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

The script refuses to overwrite an evidence directory. Use a new workspace and state for each rerun. Its final cleanup stops the owned process and closes the capture server after normal completion or a handled exception. If forcibly killed, inspect and stop any remaining owned child before deleting the lab files.

A rare port-allocation collision can fail readiness. Inspect `evidence/alertmanager.log` and retry in a fresh directory rather than attaching the test to a running production process.

## 4. Inspect both absence and positive evidence

```bash
cat alertmanager.yml
cat evidence/result.json
cat evidence/initial-api.json
cat evidence/after-early-resolution-api.json
python3 - <<'PYTHON'
import json
from pathlib import Path
for line in Path('evidence/notifications.jsonl').read_text().splitlines():
    event = json.loads(line)
    body = event['body']
    print(event['at'], body['groupLabels']['scope'], body['status'],
          body['groupKey'],
          [(a['fingerprint'], a['status']) for a in body['alerts']])
PYTHON
```

In the local December 1 run, early resolution was submitted **2.007459 seconds** after initial submission, and observation lasted **14.047109 seconds**. The short group produced **zero** captures. The measured control messages were:

| Scope | Firing received after initial submission | Recovery received after initial submission |
|---|---|---|
| `control` | 1.002922 seconds | 3.002960 seconds |
| `survivor` | 10.003005 seconds | 12.003260 seconds |

These are actual local measurements, not predicted output or deployment outcomes. Your result file records your own times.

Read `short_notifications` alongside the two control pairs, not on its own. The raw capture should show no `short` entry; it should show one firing and one recovery for each control. The active API snapshot after the early update should contain only the survivor. Submission files retain the exact original and resolved payloads and their clocks.

The observation stops after both controls recover and at least fourteen seconds elapse from initial submission. It establishes this bounded local result. It does not prove that an external incident provider keeps a full history, that every later message is impossible, or that a production alerting path is healthy.

## 5. Make the checker catch a shorter wait

The lab-only `--short-wait` switch changes the main route to a one-second initial wait, leaving the intended quiet requirement intact. The short alert should now notify before the sender resolves it. Preserve the correct evidence by using a separate directory:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --short-wait > regression.log 2>&1; then
    echo 'FAIL: shortened initial wait escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL quiet short: received a notification during observation' \
    regression.log
)
```

Syntax validation still succeeds. The exact failure demonstrates that the checker notices a policy change that makes the brief alert visible. A generic process or download error does not count as proof. Inspect the negative configuration and capture to confirm the early firing message.

To verify the correction again, copy the unchanged script and binaries into another new directory and run without the switch. Nothing in this mutation edits a production configuration.

## 6. Decide which brief failures should notify

An initial wait trades prompt notification against grouping and noise reduction. Decide whether a short interruption should page someone before changing the value. Alertmanager's group wait is also separate from a Prometheus rule's `for` duration: this lab starts after Alertmanager has received alerts and does not test rule evaluation.

For a real policy change, preserve the complete known-good configuration and record the effective inherited timers. Validate the candidate with matching tools, then test fresh groups, existing groups, brief failures, long failures, and older start times at isolated destinations. Include inhibition and external provider behavior in separate acceptance cases.

Roll out through the reviewed change procedure and inspect actual lifecycle messages. If acceptance fails, restore the prior complete configuration through the same validated procedure and repeat the test. This lab performs no live reload and makes no recommendation to lower production waits to these demonstration values.

## Troubleshooting and cleanup

| Observation | Investigate |
|---|---|
| All three groups are quiet | Verify capture server health, readiness, routing, process logs, and submission status. Quiet controls invalidate the conclusion. |
| Short alert notifies unexpectedly | Inspect effective wait, actual resolution phase, fresh start time, grouping, and previous notification history. |
| Survivor never fires | Confirm its future end time, root route, suppression state, and observation duration. |
| An unexpected second group appears during resolution | Compare labels exactly; changed labels create another alert identity. |
| API view loses the short alert but no recovery arrives | The first notification may never have happened. Read the initial-wait policy and control evidence before treating it as receiver failure. |

No production service was changed. Keep the workspace for review, or inspect its exact path and delete the disposable evidence and state after the owned processes stop:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deletion.
rm -r -- "$lab_dir"
```

## Official references

Reviewed December 1, 2026. Current docs may include changes beyond this historical baseline; the pinned links establish this lab's mechanism and fields.

- [Alertmanager initial wait, grouping, and webhook settings](https://prometheus.io/docs/alerting/latest/configuration/).
- [Alerts API and client resend expectations](https://prometheus.io/docs/alerting/latest/alerts_api/).
- [Pinned 0.28.1 dispatcher and initial timer](https://github.com/prometheus/alertmanager/blob/v0.28.1/dispatch/dispatch.go).
- [Pinned 0.28.1 initial notification logic](https://github.com/prometheus/alertmanager/blob/v0.28.1/notify/notify.go).
- [Pinned 0.28.1 API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: test how an older alert start time affects the initial notification wait.
