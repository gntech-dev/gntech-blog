---
title: "Test Explicit Alert End Times Against the Default Resolve Timeout"
description: "Compare an omitted endsAt field with an explicit future deadline, observe fallback expiry, and verify that resolve_timeout does not override the explicit end in an isolated Alertmanager lab."
date: 2026-12-02T17:00:00-04:00
draft: false
ShowToc: true
tags: [alertmanager, prometheus, monitoring, testing, homelab]
keywords: [Alertmanager endsAt, resolve_timeout, alert expiry, recovery notification]
summary: "A disposable webhook lab observes fallback expiry, checks an explicit deadline survives longer, and catches an accidentally omitted end time."
cover:
  image: "/images/posts/alertmanager-end-time/featured.webp"
  alt: "A brass hourglass and a sealed appointment card between glowing amber and blue notification envelopes on a homelab desk overlooking a mountain lake at dusk."
  caption: "AI-generated conceptual editorial artwork; not a deployment screenshot or technical diagram."
  relative: false
---

An alert can recover because its sender explicitly resolved it, or because its last known lifetime expired. Those can produce similar messages at a webhook, but they point to different operational questions. Is the service healthy, or did the sender stop refreshing its alert?

This companion to [Infrastructure Series Part 11 — Monitoring and Observability](/posts/2026-11-05-gntech-infrastructure-part-11-monitoring/) compares two API submissions on one isolated route. One omits `endsAt`; the other supplies an end sixteen seconds in the future. A six-second global resolve timeout lets us observe the fallback expire while the explicitly dated alert stays active.

## Verification status

| Area | Evidence and limits |
|---|---|
| Preparation | Current official configuration/API documentation and pinned API implementation/schema reviewed December 2, 2026. |
| Executed locally | Checksum-verified Alertmanager/amtool 0.28.1 passed configuration validation, API deadline checks, fallback expiry, a nine-second explicit-alert guard, and both lifecycle/identity checks. Removing the explicit end triggered the expected early-recovery failure. |
| Version assumption | 0.28.1 is a historical isolated lab baseline, not a current production recommendation. Repeat on the release selected for deployment. |
| Not exercised | No production service, Prometheus rule evaluation, external paging, resend refresh, natural expiry at the sixteen-second explicit deadline, retries, reload, restart, or replica. |

## 1. Identify which deadline is in use

The [current configuration reference](https://prometheus.io/docs/alerting/latest/configuration/) describes `resolve_timeout` as the fallback for alerts that do not supply an end time. It also notes that this setting does not affect normal alerts from Prometheus, which include end times. Changing this value is not a general way to control when Prometheus declares a rule healthy.

The [Alerts API documentation](https://prometheus.io/docs/alerting/latest/alerts_api/) explains that an omitted `endsAt` receives a deadline based on the current time plus the resolve timeout. Clients should resend firing alerts; omitting that refresh is deliberate in this short test. It is not a recommended production sender design.

![Deadline selection: use a supplied end time, otherwise assign the server's current time plus resolve_timeout; notification timing remains a separate stage.](/images/posts/alertmanager-end-time/deadline-selection.svg)

*Conceptual deadline selection, not a measured timeline. Expiry changes alert state; group processing and receiver delivery happen separately.*

The [pinned API implementation](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/api.go) applies the fallback when the decoded end time is zero. This fixture compares an absent field with a valid explicit timestamp; it does not test every empty, zero, or malformed representation.

| Fixture | Initial end-time input | Required evidence |
|---|---|---|
| `fallback` | Field omitted | API assigns a deadline near six seconds; recovery arrives after expiry without another submission. |
| `explicit` | Timestamp about sixteen seconds ahead | API retains that deadline; alert stays active past nine seconds, then accepts a separate explicit resolution. |

Both groups use `group_wait: 1s`, `group_interval: 2s`, `repeat_interval: 1h`, the same receiver, and `send_resolved: true`. Their different `scope` labels create independent groups. A recovery notification reports the alert's state; it does not by itself prove the underlying service became healthy.

## 2. Prepare a disposable process

Use Linux amd64, Bash, Python 3, `curl`, `tar`, `awk`, and `sha256sum`. Allow about twenty seconds for the correct run and negative control, plus downloads. Run all blocks in one Bash session. No root access, credentials, or public listener are required.

Download the official historical lab binaries and verify the archive against the release checksum file before extraction. This checks byte integrity against that file, not an independent publisher signature.

```bash
set -euo pipefail
lab_dir="$(mktemp -d -t gntech-end-time-XXXXXX)"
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

Keep the checksum and version output with your evidence. Select an approved current production release separately and repeat the assertions there.

## 3. Observe expiry and a retained explicit deadline

The script writes the complete configuration, validates it, and starts its own Alertmanager and webhook on loopback. Clustering is disabled. It creates fresh start times after readiness succeeds, submits both alerts once, and records their effective deadlines from the active API view.

After initial firing messages arrive, the fallback alert is left untouched. The script waits for its recovery, but rejects any explicit-alert recovery during the nine-second guard. The next API snapshot must contain only the explicit alert with its original future deadline. The active view excludes expired alerts; it is not a permanent event archive.

The sender then resolves the explicit alert before that future deadline, keeping its labels and start time unchanged. Its recovery must match that update. We do **not** wait for natural expiry at sixteen seconds. The comparison establishes that the six-second fallback did not override the supplied deadline during this observation.

The checker verifies one firing and one resolved message per group, one member per payload, and preserved group keys, fingerprints, labels, annotations, and start times. Recovery end times are compared with the initial API deadline for the fallback and the later submitted resolution for the explicit group. A ten-millisecond timestamp tolerance allows API serialization precision differences.

UTC timestamps make evidence readable; monotonic readings measure elapsed time within the process. The six-second fallback, nine-second guard, and broad local timing bands are regression fixtures, not delivery SLAs. The [API's resend expectations](https://prometheus.io/docs/alerting/latest/alerts_api/) still apply to a real sender.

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

def guard_explicit():
    if captures('explicit', 'resolved'):
        raise RuntimeError('FAIL explicit: recovered during nine-second fallback guard')

def wait_for(test, description, seconds=8, guard=False):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('Alertmanager exited; inspect its log')
        if guard:
            guard_explicit()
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
    explicit_deadline = started + timedelta(seconds=16)
    alerts = {s: {'labels': {'alertname': 'EndTimeProbe', 'scope': s},
                  'annotations': {'summary': 'Synthetic end-time comparison'},
                  'startsAt': stamp(started)} for s in ('fallback', 'explicit')}
    if '--omit-explicit-end' not in sys.argv:
        alerts['explicit']['endsAt'] = stamp(explicit_deadline)
    initial = submit(list(alerts.values()), 'initial-submission.json')
    active = snapshot('initial-api.json')
    if set(active) != set(alerts) or any(a['status']['state'] != 'active' for a in active.values()):
        raise RuntimeError('Expected both submitted alerts active initially')
    fingerprints = {s: a['fingerprint'] for s, a in active.items()}
    fallback_end = instant(active['fallback']['endsAt'])
    assigned_seconds = (fallback_end - instant(initial['at'])).total_seconds()
    if not 5 <= assigned_seconds <= 7:
        raise RuntimeError('Fallback API deadline missed the six-second fixture')
    wait_for(lambda: all(captures(s, 'firing') for s in alerts), 'both firing notifications')
    wait_for(lambda: bool(captures('fallback', 'resolved')), 'fallback expiry recovery', seconds=9, guard=True)
    wait_for(lambda: time.monotonic() >= initial['mono'] + 9, 'fallback guard completion', seconds=5, guard=True)
    guard_explicit()
    after = snapshot('after-fallback-api.json')
    if set(after) != {'explicit'}:
        raise RuntimeError('Expected only explicit alert active after fallback expiry')
    if abs((instant(after['explicit']['endsAt']) - explicit_deadline).total_seconds()) > 0.01:
        raise RuntimeError('Explicit API deadline changed')
    if time.monotonic() - initial['mono'] >= 13:
        raise RuntimeError('Missed manual resolution window before explicit deadline')
    manual_end = now() - timedelta(milliseconds=100)
    manual = submit([{**alerts['explicit'], 'endsAt': stamp(manual_end)}], 'explicit-resolution.json')
    wait_for(lambda: bool(captures('explicit', 'resolved')), 'explicit manual recovery', seconds=4)
    fallback_result = verify_pair('fallback', fallback_end)
    if not 5 <= fallback_result['recovery_receive_seconds'] <= 10:
        raise RuntimeError('Fallback recovery missed local timing band')
    result = {'resolve_timeout_seconds': 6,
              'assigned_fallback_end_seconds': round(assigned_seconds, 6),
              'explicit_initial_ends_at': stamp(explicit_deadline),
              'manual_resolution_seconds': round(manual['mono'] - initial['mono'], 6),
              'groups': {'fallback': fallback_result,
                         'explicit': verify_pair('explicit', manual_end)}}
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('PASS deadline selection, guard and lifecycle:', json.dumps(result), flush=True)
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

Each run refuses to overwrite its evidence directory. Use fresh state and a new workspace for reruns. The script stops its owned process and closes the capture server after completion or a handled exception. If forcibly killed, inspect and stop any remaining owned child before deleting the files.

A rare port-allocation collision can fail readiness. Inspect `evidence/alertmanager.log` and retry in a new workspace; do not point the drill at a production listener.

## 4. Read expiry evidence separately from receive timing

```bash
cat alertmanager.yml
cat evidence/initial-submission.json
cat evidence/initial-api.json
cat evidence/after-fallback-api.json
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

During local preparation on December 2, the API-assigned fallback end was **6.003075 seconds** after submission began. Its recovery reached the local webhook at **7.008698 seconds**. The explicit alert remained active through the guard; its manual resolution began at **9.036212 seconds**, and recovery arrived at **11.013517 seconds**. These are measured local observations, not predicted output or deployment results. Your result file records your own times.

The gap between expiry and receiver arrival is expected to include group processing and transport. Do not replace the effective end time with the webhook's arrival timestamp. Inspect the submitted fields, initial API deadline, post-fallback API state, and captured lifecycle together.

This test stops after both recoveries. It does not establish indefinite or exactly-once delivery. It also does not certify that an external incident provider distinguishes timeout expiry from a service recovery in its own interface.

## 5. Catch an accidentally omitted explicit end

The lab-only `--omit-explicit-end` switch removes the future end from the explicit fixture. Both groups now use the fallback, while the intended nine-second explicit-alert guard remains unchanged. Preserve the correct evidence in another directory:

```bash
mkdir negative-control
cp drill.py amtool alertmanager negative-control/
(
  cd negative-control
  if python3 drill.py --omit-explicit-end > regression.log 2>&1; then
    echo 'FAIL: omitted explicit end escaped detection' >&2
    exit 1
  fi
  grep -F 'RuntimeError: FAIL explicit: recovered during nine-second fallback guard' \
    regression.log
)
```

Configuration validation still passes. The specific failure demonstrates that the lifecycle checker detects a payload regression, even though the YAML is valid. A generic startup or download error does not count. Inspect the negative submission, API deadlines, and capture to confirm what changed.

To verify the correction again, copy the unchanged script and binaries into a new directory and run without the switch. No production sender or configuration is modified by this experiment.

## 6. Review sender behavior before changing the timeout

When an alert unexpectedly resolves, first identify the sender and inspect whether it supplies `endsAt`. Compare that deadline with the last update and actual sender health. A missing refresh from a custom client can look like recovery even when the underlying condition is still broken.

Preserve actual event times and follow the documented resend contract. Prefer Prometheus rules for ordinary monitoring; treat a custom API client as a component that needs its own failure tests. Test refresh extension, sender interruption, and external incident correlation separately. This article deliberately exercises a single unrefreshed submission.

Before a real change, preserve the complete known-good configuration and sender payload schema. Validate the candidate, test at isolated destinations, and record the observed lifecycles. Apply through the reviewed change process; if acceptance fails, restore the prior complete configuration and sender behavior through the same validated procedure and retest. This lab performs no live reload.

## Troubleshooting and cleanup

| Observation | Investigate |
|---|---|
| Both groups expire under the fallback | Check serialization: did the supposedly explicit end reach the API? |
| Fallback stays active longer than expected | Inspect repeated submissions, effective timeout, current API deadline, and whether an end was actually supplied. |
| Expiry and notification arrive at different times | Separate lifecycle expiry from group-processing opportunities and receiver latency. |
| A recovery has a different identity | Compare labels, fingerprint, group key, and start time across the pair. |
| Increasing resolve_timeout changes nothing for Prometheus alerts | Inspect their supplied end times and rule behavior; the fallback is not the governing input. |

No production service was changed. Keep the workspace for review, or inspect its exact path and remove the disposable evidence and state after its processes stop:

```bash
printf 'Lab directory: %s\n' "$lab_dir"
cd ..
# Review the printed path before deletion.
rm -r -- "$lab_dir"
```

## Official references

Reviewed December 2, 2026. Current docs may include changes beyond the historical baseline; pinned implementation/schema links establish this lab's fields and deadline selection.

- [Alertmanager resolve timeout and notification configuration](https://prometheus.io/docs/alerting/latest/configuration/).
- [Alerts API end times and client expectations](https://prometheus.io/docs/alerting/latest/alerts_api/).
- [Pinned 0.28.1 API deadline assignment and active filtering](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/api.go).
- [Pinned 0.28.1 API schema](https://github.com/prometheus/alertmanager/blob/v0.28.1/api/v2/openapi.yaml).
- [Official Alertmanager 0.28.1 release assets](https://github.com/prometheus/alertmanager/releases/tag/v0.28.1).

Next planned topic: test how a repeated API submission extends an alert's fallback deadline.
