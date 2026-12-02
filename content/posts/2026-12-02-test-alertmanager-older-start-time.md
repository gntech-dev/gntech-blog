---
title: "Test How an Older Alert Start Time Changes the Initial Wait"
description: "Compare fresh and thirty-second-old Alertmanager API alerts with the same ten-second group wait, measure first delivery, and catch a timestamp regression."
date: 2026-12-02T05:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager startsAt, group_wait, older alert start time, first notification timing]
summary: "A disposable webhook lab separates alert start time from submission time and measures how an older start affects a new group's first notification."
cover:
  image: "/images/posts/alertmanager-older-start/featured.webp"
  alt: "A brass mechanical clock between an aged sealed envelope and a fresh envelope, with a homelab server and laptop overlooking a mountain lake at dawn."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

A ten-second group wait does not always produce ten seconds of silence after an API request. The alert's reported start time can matter too. If an incident began earlier and reaches Alertmanager later, its first notification may arrive sooner than a freshly started incident's message.

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) compares those cases using one route, one receiver, and two separate groups. One synthetic alert starts now; the other reports a start thirty seconds earlier. Both remain firing until their first messages have arrived, then both receive explicit resolutions.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Current official configuration/API documentation and pinned dispatcher/API schema reviewed December 2, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed configuration validation, active API checks, early/late first-delivery assertions, a fresh-group quiet guard, and both lifecycle/identity checks. Removing the older start triggered the intended early-delivery timeout. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat on the selected deployment version. |
| Not exercised | No production alert, Prometheus rule evaluation, external paging, transport backlog, retry failure, reload, restart, replica, or exact delivery-time guarantee. |

## 1. Separate event time from arrival time

The [Alerts API documentation](https://prometheus.io/docs/alerting/latest/alerts_api/) defines `startsAt` as the alert's firing time. Our submission clock records when the local sender begins its POST. Those are separate timestamps. A thirty-second-old start in this fixture is deliberately synthetic; no request is held in a real queue for thirty seconds.

The [current configuration reference](https://prometheus.io/docs/alerting/latest/configuration/) describes `group_wait` as the initial wait for a new group. For the historical version tested here, the [pinned dispatcher implementation](https://github.com/prometheus/alertmanager/blob/v0.28.1/dispatch/dispatch.go) adds an important detail: before a group's first flush, inserting an alert whose start time plus group wait is already in the past resets its timer to zero.

![Pinned Alertmanager 0.28.1 decision: before the first group flush, an alert whose start plus group wait is in the past resets the timer to zero; otherwise the existing initial timer remains.](/images/posts/alertmanager-older-start/initial-timer-decision.svg)

*This is a diagram of the pinned insertion decision, not a measured timeline or a guarantee of immediate webhook delivery. Other notification stages still apply.*

For this test:

| Group | Reported start relative to submission | Shared group wait | Expected local observation |
|---|---|---|---|
| `fresh` | Near the submission time | 10 seconds | Quiet for the first six seconds; first message around ten seconds. |
| `aged` | About thirty seconds earlier | 10 seconds | First message within the four-second early band. |

This does **not** establish a general formula that subtracts every alert's age from its wait. We test one start well beyond the threshold and one fresh start, using new groups with clean state. It also does not justify changing event timestamps to force faster paging.

## 2. Prepare an isolated lab

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow roughly twenty seconds for the correct run and negative control, plus downloads. Run the blocks in one Bash session. No root access, credentials, or public listener are required.

Download the official historical lab binaries and verify the archive against the release checksum file before extracting it. This checks byte integrity against that file, not an independent publisher signature.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-older-start-XXXXXX)"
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

## 3. Compare two new groups with identical timers

The script writes the entire configuration and validates it using the matching `amtool`. It starts its own loopback-only Alertmanager and capture server, disables clustering, and creates fresh timestamps only after readiness succeeds. No old alert JSON or notification history is reused.

Both alerts share `group_wait: 10s`, `group_interval: 2s`, `repeat_interval: 1h`, the receiver, and annotation content. The `scope` label separates them into distinct groups; it is not a matcher selecting different timers. Their only intended timing input difference is `startsAt`. Future end times keep them firing during the comparison.

The checker requires the aged group's first firing message within four seconds, no fresh-group message during the first six seconds, and fresh first delivery between nine and thirteen seconds. It also requires at least six seconds of separation. These are local regression bands for this fixture, not delivery SLAs.

Once both first messages arrive, the sender preserves each alert's labels and start time and changes only its end time to a recent past instant. Both recovery messages must match their original group keys, fingerprints, content, start times, and submitted resolution time. UTC timestamps support reading the capture; monotonic readings measure elapsed time in this process.

The [official API guidance](https://prometheus.io/docs/alerting/latest/alerts_api/) recommends Prometheus rules for normal operation and documents client resend expectations. This brief synthetic sender tests Alertmanager in isolation and is not a production client implementation.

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
Path('alertmanager.yml').write_text(f'''route:
  receiver: capture
  group_by: [alertname, scope]
  group_wait: 10s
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

def submit(payload, name):
    clock = {'at': stamp(now()), 'mono': time.monotonic()}
    (evidence / name).write_text(json.dumps({'clock': clock, 'alerts': payload}, indent=2) + '\n')
    request = Request(api + '/api/v2/alerts', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=3) as response:
        if response.status != 200:
            raise RuntimeError(f'Unexpected submission status: {response.status}')
    return clock

def verify_pair(scope):
    firing, resolved = captures(scope, 'firing'), captures(scope, 'resolved')
    if len(firing) != 1 or len(resolved) != 1 or len(captures(scope)) != 2:
        raise RuntimeError(f'Unexpected notification counts for {scope}')
    first, last = firing[0]['body'], resolved[0]['body']
    if first['groupKey'] != last['groupKey']:
        raise RuntimeError('Group key changed across recovery')
    for body, status in ((first, 'firing'), (last, 'resolved')):
        if len(body['alerts']) != 1 or body['alerts'][0]['status'] != status:
            raise RuntimeError('Unexpected group membership or status')
        alert = body['alerts'][0]
        if any(alert[k] != alerts[scope][k] for k in ('labels', 'annotations')):
            raise RuntimeError('Alert content changed')
        if instant(alert['startsAt']) != starts[scope] or alert['fingerprint'] != fingerprints[scope]:
            raise RuntimeError('Alert identity changed')
    if instant(last['alerts'][0]['endsAt']) != instant(resolved_end):
        raise RuntimeError('Recovery end time differs from explicit resolution')
    return {'first_receive_seconds': round(firing[0]['mono'] - initial['mono'], 6),
            'recovery_receive_seconds': round(resolved[0]['mono'] - initial['mono'], 6),
            'submitted_starts_at': stamp(starts[scope])}

try:
    process = subprocess.Popen([
        './alertmanager', '--config.file=alertmanager.yml', '--storage.path=state',
        f'--web.listen-address=127.0.0.1:{port}', '--cluster.listen-address=',
    ], stdout=log, stderr=subprocess.STDOUT)
    wait_for(ready, 'readiness')
    fresh = now()
    age_seconds = 0 if '--erase-age' in sys.argv else 30
    starts = {'fresh': fresh, 'aged': fresh - timedelta(seconds=age_seconds)}
    alerts = {s: {'labels': {'alertname': 'StartAgeProbe', 'scope': s},
                  'annotations': {'summary': 'Synthetic start-age comparison'},
                  'startsAt': stamp(starts[s]),
                  'endsAt': stamp(fresh + timedelta(minutes=5))} for s in starts}
    initial = submit(list(alerts.values()), 'initial-submission.json')
    with urlopen(api + '/api/v2/alerts', timeout=3) as response:
        active = json.load(response)
    (evidence / 'initial-api.json').write_text(json.dumps(active, indent=2) + '\n')
    if len(active) != 2 or any(a['status']['state'] != 'active' for a in active):
        raise RuntimeError('Expected both submitted alerts active initially')
    fingerprints = {a['labels']['scope']: a['fingerprint'] for a in active}
    if set(fingerprints) != set(starts):
        raise RuntimeError('Unexpected API scope labels')
    wait_for(lambda: bool(captures('aged', 'firing')), 'aged initial notification', seconds=4)
    aged_first = captures('aged', 'firing')[0]['mono'] - initial['mono']
    if not 0 <= aged_first <= 4:
        raise RuntimeError('Aged first delivery missed the local early band')
    while time.monotonic() < initial['mono'] + 6:
        if process.poll() is not None:
            raise RuntimeError('Alertmanager exited during quiet guard')
        if captures('fresh'):
            raise RuntimeError('FAIL quiet fresh: notification arrived before six-second guard ended')
        time.sleep(0.05)
    wait_for(lambda: bool(captures('fresh', 'firing')), 'fresh initial notification', seconds=8)
    fresh_first = captures('fresh', 'firing')[0]['mono'] - initial['mono']
    if not 9 <= fresh_first <= 13 or fresh_first - aged_first < 6:
        raise RuntimeError('Fresh/aged delivery separation failed')
    resolved_end = stamp(now() - timedelta(milliseconds=100))
    submit([{**a, 'endsAt': resolved_end} for a in alerts.values()], 'resolved-submission.json')
    wait_for(lambda: all(captures(s, 'resolved') for s in starts), 'both recoveries', seconds=4)
    result = {'group_wait_seconds': 10, 'aged_offset_seconds': age_seconds,
              'early_quiet_guard_seconds': 6,
              'groups': {s: verify_pair(s) for s in starts}}
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('PASS first delivery, quiet guard and identity:', json.dumps(result), flush=True)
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

Each run refuses to overwrite its evidence directory. Use a fresh workspace and state for reruns. The script stops its owned child and closes the webhook after completion or a handled exception. If forcibly killed, inspect and stop any remaining owned child before deleting the files.

A rare port-allocation race can fail readiness. Inspect `evidence/alertmanager.log` and retry in a fresh directory; do not point the drill at a production listener.

## 4. Inspect the submitted times and captured messages

```bash
cat alertmanager.yml
cat evidence/initial-submission.json
cat evidence/initial-api.json
cat evidence/result.json
python3 - <<'PYTHON'
import json
from pathlib import Path
for line in Path('evidence/notifications.jsonl').read_text().splitlines():
    event = json.loads(line)
    body = event['body']
    print(event['at'], body['groupLabels']['scope'], body['status'],
          body['groupKey'],
          [(a['fingerprint'], a['startsAt']) for a in body['alerts']])
PYTHON
```

During local preparation on December 2, first delivery arrived **0.002077 seconds** after initial submission began for `aged` and **10.006152 seconds** afterward for `fresh`. Recovery receipts were **12.008073** and **12.003831 seconds** after initial submission, respectively. These are measured local observations, not predicted output or a deployment result. Your result file records your own times.

Read first-receive values alongside the submitted starts and shared configuration. A very small receive gap does not mean zero processing cost. The receiver timestamp includes local scheduling and transport, and it is not an internal timer timestamp.

The script verifies one firing and one recovery per group within this sample, with one member in each message. The initial API snapshot also verifies both groups are active and supplies their fingerprints. It stops after both recoveries, so later behavior and indefinite repeat cadence remain outside the observation.

## 5. Prove the early-delivery assertion can fail

The lab-only `--erase-age` switch gives the `aged` fixture a fresh start too. It keeps the shared ten-second wait and intended four-second early-delivery requirement unchanged. Preserve the correct evidence by running the mutation in another directory:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --erase-age > regression.log 2>&1; then
    echo 'FAIL: erased age escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: Timeout: aged initial notification' regression.log
)
```

Configuration validation still succeeds, but no early aged message arrives in its acceptance window. Check the exact error so an unrelated startup or download failure does not count as a successful negative control. Compare the two initial submission files to confirm the changed start time.

To verify the correction again, copy the unchanged script and binaries into a new directory and run without the switch. No production configuration or timestamp is changed by this experiment.

## 6. Diagnose real first-notification timing

Keep the alert's actual firing time, sender submission time, Alertmanager receipt evidence, and receiver arrival time distinct. Check clock synchronization and timezone conversion before blaming a short timer. A replayed event, custom sender, or stale fixture can report a much older start even when its HTTP request is new.

Preserve true event timestamps. Do not backdate alerts to manufacture urgency or reset an ongoing incident's start just to reproduce a fresh test. Record the exact version and effective route values, then use isolated destinations to test old starts, fresh starts, existing groups, and suppression separately.

Before a real timing-policy change, preserve the complete known-good configuration and validate the candidate with matching tools. Apply it through the reviewed change process and inspect a synthetic lifecycle afterward. If acceptance fails, restore the previous complete configuration through the same validated procedure and retest. This lab performs no live reload.

## Troubleshooting and cleanup

| Observation | Check next |
|---|---|
| Both groups notify immediately | Inspect both submitted starts, group history, effective wait, and clock skew. |
| Both groups wait around ten seconds | Confirm the aged start survived serialization and is actually older than the tested threshold; inspect the selected version. |
| Fresh group notifies in the quiet guard | Check reused state, older-than-intended timestamps, inherited settings, and unexpected group members. |
| Recovery belongs to another group | Compare labels, fingerprint, start time, and group key across the pair. |
| Production timings differ from this loopback sample | Inspect suppression, receiver latency, failed sends, load, and version differences. |

No production service was changed. Preserve the workspace for review, or inspect its exact path and remove the disposable evidence and state after its processes stop:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deletion.
rm -r -- "$lab_dir"
```

## Official references

Reviewed December 2, 2026. Current docs may describe features beyond the historical baseline; the pinned source/schema links establish this lab's mechanism and fields.

- [Alertmanager initial group wait and webhook configuration](https://prometheus.io/docs/alerting/latest/configuration/).
- [Alerts API timestamps and client expectations](https://prometheus.io/docs/alerting/latest/alerts_api/).
- [Pinned 0.28.1 dispatcher timer creation and insertion logic](https://github.com/prometheus/alertmanager/blob/v0.28.1/dispatch/dispatch.go).
- [Pinned 0.28.1 API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official Alertmanager 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: compare explicit alert end times with resolve_timeout in an isolated API lab.
