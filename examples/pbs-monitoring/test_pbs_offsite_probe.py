import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

def load(name, file):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

probe = load('probe', 'pbs-offsite-probe.py')
restore = load('restore', 'record-restore-success.py')

class InventoryTests(unittest.TestCase):
    def test_exact_group_and_newest(self):
        rows = [dict(zip(['backup-type','backup-id','backup-time'], x)) for x in
                [('vm','101',400), ('vm','101',500), ('vm','102',900), ('host','101',800)]]
        self.assertEqual(probe.newest_snapshot(rows, 'vm/101', 1000), 500)

    def test_empty_successful_inventory(self):
        self.assertEqual(probe.newest_snapshot([], 'vm/101', 1000), 0)
        self.assertIn('group_present 0', probe.metrics(True, 0, 1000))
        self.assertIn('query_success 1', probe.metrics(True, 0, 1000))

    def test_invalid_and_future_timestamps(self):
        for timestamp in ['500', True, -1, float('nan'), 1500]:
            with self.subTest(timestamp=timestamp), self.assertRaises(ValueError):
                probe.newest_snapshot([{'backup-type':'vm','backup-id':'101',
                                        'backup-time':timestamp}], 'vm/101', 1000)

    def test_failure_replaces_previous_success(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'inventory.prom'
            env={'PBS_REPOSITORY':'example','PBS_EXPECTED_GROUP':'vm/101',
                 'PBS_TEXTFILE':str(path),'PBS_NAMESPACE':'test'}
            def good(command, **kwargs):
                self.assertEqual(kwargs['timeout'], 60)
                self.assertIn('--ns', command)
                return SimpleNamespace(stdout=json.dumps([
                    {'backup-type':'vm','backup-id':'101','backup-time':500}]))
            self.assertEqual(probe.collect(env, run=good, clock=lambda:1000), 0)
            self.assertIn('query_success 1', path.read_text())
            def failed(*a, **kw):
                raise subprocess.CalledProcessError(1, a[0], stderr='secret')
            self.assertEqual(probe.collect(env, run=failed, clock=lambda:1001), 1)
            self.assertIn('query_success 0', path.read_text())
            self.assertNotIn('secret', path.read_text())
            self.assertEqual(list(Path(d).glob('*.tmp')), [])

    def test_malformed_json_is_failure(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'inventory.prom'
            env={'PBS_REPOSITORY':'example','PBS_EXPECTED_GROUP':'vm/101',
                 'PBS_TEXTFILE':str(path)}
            self.assertEqual(probe.collect(env,
                run=lambda *a,**kw:SimpleNamespace(stdout='{}'),clock=lambda:1000),1)
            self.assertIn('query_success 0',path.read_text())

class RestoreEvidenceTests(unittest.TestCase):
    def test_matching_content_records_timestamp(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); (root/'marker.txt').write_bytes(b'expected\n')
            digest=hashlib.sha256(b'expected\n').hexdigest()
            (root/'baseline').write_text(digest+'  marker.txt\n')
            restore.record(root/'baseline',root,root/'restore.prom',clock=lambda:1234)
            self.assertIn('timestamp_seconds 1234', (root/'restore.prom').read_text())

    def test_mismatch_does_not_advance_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); (root/'marker.txt').write_bytes(b'wrong\n')
            (root/'baseline').write_text(hashlib.sha256(b'expected\n').hexdigest()+'  marker.txt\n')
            metric=root/'restore.prom'; metric.write_text('previous evidence\n')
            with self.assertRaises(ValueError):
                restore.record(root/'baseline',root,metric,clock=lambda:1234)
            self.assertEqual(metric.read_text(),'previous evidence\n')

    def test_path_escape_and_empty_baselines_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for content in ['', '0'*64+'  ../elsewhere\n']:
                (root/'baseline').write_text(content)
                with self.assertRaises(ValueError):
                    restore.verify(root/'baseline', root)

if __name__ == '__main__':
    unittest.main()
