import copy
import unittest

from src.incident_id_audit import review_ids


class IncidentIdAuditTests(unittest.TestCase):
    def test_synthetic_variants_grouped_without_rewrite(self):
        incident = 'synthetic:l:f'
        rows = [dict(label='L', scenario_family='f', incident_id=incident,
                     source_id=f'{incident}:config-{i:02d}', variant_id=f'{incident}:config-{i:02d}',
                     workload=f'w{i}') for i in range(1, 11)]
        before = copy.deepcopy(rows)
        report = review_ids(rows)
        self.assertEqual(report['incident_count'], 1)
        self.assertEqual(report['observed_convention_violations'], [])
        self.assertEqual(report['synthetic_config_01_to_10_deviations'], [])
        self.assertEqual(rows, before)

    def test_mismatch_is_flagged_not_silently_repaired(self):
        rows = [dict(label='L', scenario_family='f', incident_id='wrong',
                     source_id='so:123', variant_id=None, workload='w')]
        report = review_ids(rows)
        self.assertEqual(len(report['observed_convention_violations']), 1)
        self.assertEqual(rows[0]['incident_id'], 'wrong')

    def test_shared_config_is_not_an_incident_error(self):
        rows = [dict(label='L', scenario_family='f', incident_id=f'incident:task/{i}',
                     source_id=f'cloud-opsbench:task/{i}', variant_id='cloud-opsbench:f:cfg-abcd',
                     workload='w') for i in (1, 2)]
        report = review_ids(rows)
        self.assertEqual(report['observed_convention_violations'], [])
        self.assertEqual(len(report['family_variant_spanning_incidents']), 1)
        self.assertEqual(report['incident_count'], 2)

    def test_old_label_word_in_stable_id_does_not_break_identity(self):
        rows = [dict(label='NEW', scenario_family='f', incident_id='synthetic:old:f',
                     source_id='synthetic:old:f:config-01', variant_id='synthetic:new:f:config-01',
                     workload='w')]
        report = review_ids(rows)
        self.assertEqual(len(report['observed_convention_violations']), 3)
        self.assertEqual(report['source_identity_inconsistencies'], [])


if __name__ == '__main__':
    unittest.main()
