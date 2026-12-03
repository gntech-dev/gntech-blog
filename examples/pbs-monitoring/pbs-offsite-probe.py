#!/usr/bin/env python3
"""Export one expected PBS group's inventory without restore credentials."""
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time


def newest_snapshot(rows, expected_group, now):
    if not isinstance(rows, list):
        raise ValueError('Inventory must be a JSON list')
    kind, ident = expected_group.split('/', 1)
    if kind not in {'vm', 'ct', 'host'} or not ident or '/' in ident:
        raise ValueError('Expected group must be type/id')
    newest = 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Invalid inventory row')
        if row.get('backup-type') != kind or str(row.get('backup-id')) != ident:
            continue
        stamp = row.get('backup-time')
        if isinstance(stamp, bool) or not isinstance(stamp, (int, float)):
            raise ValueError('Invalid snapshot timestamp')
        if not math.isfinite(stamp) or stamp <= 0 or stamp > now + 300:
            raise ValueError('Snapshot timestamp outside expected range')
        newest = max(newest, stamp)
    return newest


def metrics(success, newest, collected):
    return (
        f'gntech_pbs_inventory_query_success {int(success)}\n'
        f'gntech_pbs_expected_group_present {int(success and newest > 0)}\n'
        f'gntech_pbs_newest_snapshot_timestamp_seconds {newest if success else 0}\n'
        f'gntech_pbs_inventory_collected_timestamp_seconds {collected}\n'
    )


def atomic_write(path, content):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                         dir=path.parent, prefix='.pbs-',
                                         suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(0o644)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def collect(env, run=subprocess.run, clock=time.time):
    command = ['proxmox-backup-client', 'snapshot', 'list', '--repository',
               env['PBS_REPOSITORY'], '--output-format', 'json']
    if env.get('PBS_NAMESPACE'):
        command += ['--ns', env['PBS_NAMESPACE']]
    success, newest = False, 0
    try:
        result = run(command, capture_output=True, text=True, timeout=60,
                     check=True)
        newest = newest_snapshot(json.loads(result.stdout),
                                 env['PBS_EXPECTED_GROUP'], clock())
        success = True
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        # Do not expose subprocess output, repository details or token errors.
        # The service status and query-success metric communicate the failure.
        success = False
    atomic_write(env['PBS_TEXTFILE'], metrics(success, newest, int(clock())))
    return 0 if success else 1


if __name__ == '__main__':
    raise SystemExit(collect(os.environ))
