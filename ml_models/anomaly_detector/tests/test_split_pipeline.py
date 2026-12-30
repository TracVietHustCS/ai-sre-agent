import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.split_pipeline import make_split


class SplitPipelineTests(unittest.TestCase):
    def fixture(self, root):
        fields = ('cpu_usage_cores', 'memory_working_set_mb', 'memory_failure_rate',
                  'network_receive_bps', 'network_transmit_bps', 'network_receive_error_rate',
                  'network_transmit_error_rate', 'network_receive_drop_rate', 'req_rate',
                  'network_transmit_drop_rate', 'disk_io_rate', 'disk_write_rate', 'response_time_sum_rate')
        records, manifest = [], []
        for group, base in enumerate((0, 3600, 7200, 10800, 14400)):
            for offset in (0, 30, 60):
                timestamp = base + offset
                value = float(group + 1)
                records.append({'timestamp': timestamp, 'label': 'NORMAL', **{f: value for f in fields}})
                manifest.append([len(records) - 1, timestamp, 'NORMAL', 'normal', 'normal', f'n{group}'])
        for group, base in enumerate((20000, 24000, 28000)):
            for offset in (0, 5):
                timestamp = base + offset
                records.append({'timestamp': timestamp, 'label': 'ANOMALY', **{f: 100.0 for f in fields}})
                manifest.append([len(records) - 1, timestamp, 'ANOMALY', f'a{group}', f'family{group}', f'a{group}'])
        data, csv_path, report = (root / 'data.json', root / 'manifest.csv', root / 'report.json')
        data.write_text(json.dumps(records), encoding='utf-8')
        with csv_path.open('w', newline='', encoding='utf-8') as stream:
            writer = csv.writer(stream)
            writer.writerow(('sample_index', 'timestamp', 'label', 'run', 'scenario_family', 'split_group'))
            writer.writerows(manifest)
        report.write_text(json.dumps({'recommended_initial_features': list(fields[:9])}), encoding='utf-8')
        return data, csv_path, report

    def test_groups_purge_and_training_scaler(self):
        with tempfile.TemporaryDirectory() as temp:
            rows, assigned, names, scaler, stats, _ = make_split(*self.fixture(Path(temp)))
            for label in ('NORMAL', 'ANOMALY'):
                groups = {r['split_group'] for r in rows if r['label'] == label}
                for group in groups:
                    kept = {assigned[i] for i, r in enumerate(rows) if r['split_group'] == group} - {'purged'}
                    self.assertLessEqual(len(kept), 1)
            kept_normal = {split: [int(rows[i]['timestamp']) for i in assigned
                                   if assigned[i] == split and rows[i]['label'] == 'NORMAL'] for split in ('train', 'validation', 'test')}
            self.assertGreaterEqual(min(kept_normal['validation']) - max(kept_normal['train']), 90)
            self.assertGreaterEqual(min(kept_normal['test']) - max(kept_normal['validation']), 90)
            train_values = [float(rows[i]['split_group'][1:]) + 1 for i in assigned
                            if assigned[i] == 'train' and rows[i]['label'] == 'NORMAL']
            self.assertAlmostEqual(scaler.mean_[0], sum(train_values) / len(train_values))
            self.assertEqual(len(names), 9)
            self.assertNotIn('label', names)
            self.assertNotIn('timestamp', names)
            self.assertEqual(sum(v['rows'] for v in stats.values()), len(rows))

    def test_manifest_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = self.fixture(Path(temp))
            text = paths[1].read_text(encoding='utf-8')
            paths[1].write_text(text.replace(',NORMAL,normal,normal,n0', ',ANOMALY,normal,normal,n0', 1), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'mismatch'):
                make_split(*paths)


if __name__ == '__main__':
    unittest.main()
