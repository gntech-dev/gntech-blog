#!/usr/bin/env python3
"""Advance restore evidence only after checking independently recorded hashes."""
import argparse
import hashlib
from pathlib import Path
import time
import importlib.util

spec = importlib.util.spec_from_file_location(
    'pbs_probe', Path(__file__).with_name('pbs-offsite-probe.py'))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def verify(checksum_file, restored_directory):
    root = Path(restored_directory).resolve(strict=True)
    count = 0
    for line in Path(checksum_file).read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        name = name.lstrip('*')
        relative = Path(name)
        if len(digest) != 64 or any(c not in '0123456789abcdefABCDEF' for c in digest):
            raise ValueError('Invalid SHA256 digest')
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Checksum paths must stay inside the restore directory')
        candidate = root / relative
        if candidate.is_symlink():
            raise ValueError('Symlink fixture is not accepted')
        path = candidate.resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Invalid restored fixture path')
        with path.open('rb') as stream:
            observed = hashlib.file_digest(stream, 'sha256').hexdigest()
        if observed.lower() != digest.lower():
            raise ValueError('Restored fixture checksum mismatch')
        count += 1
    if count == 0:
        raise ValueError('Empty checksum baseline')
    return count


def record(checksum_file, restored_directory, metric_file, clock=time.time):
    verify(checksum_file, restored_directory)
    probe.atomic_write(metric_file,
        f'gntech_pbs_last_verified_restore_timestamp_seconds {int(clock())}\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checksum-file', required=True)
    parser.add_argument('--restored-directory', required=True)
    parser.add_argument('--metric-file', required=True)
    args = parser.parse_args()
    record(args.checksum_file, args.restored_directory, args.metric_file)
    print('Recorded verified file-restore evidence')
