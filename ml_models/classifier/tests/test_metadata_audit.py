import copy
import unittest

from src.metadata_audit import summarize_metadata


class MetadataAuditTests(unittest.TestCase):
    def test_null_keys_are_not_grouped_and_composite_keys_preserve_scope(self):
        rows = [
            dict(incident_id='i1', scenario_family='a', variant_id='v1', workload='w', source_id='s1'),
            dict(incident_id='i1', scenario_family='b', variant_id='v1', workload='w', source_id='s2'),
            dict(incident_id='i2', scenario_family='a', variant_id=None, workload='w', source_id='s1'),
            dict(incident_id='i3', scenario_family='b', variant_id=None, workload='w', source_id='s1'),
        ]
        before = copy.deepcopy(rows)
        result = summarize_metadata(rows)
        groups = {tuple(g['keys']): g for g in result['candidate_group_summaries']}
        self.assertEqual(groups[('incident_id',)]['groups'], 3)
        self.assertEqual(groups[('source_id', 'incident_id')]['groups'], 4)
        self.assertEqual(groups[('scenario_family', 'variant_id')]['groups'], 2)
        self.assertEqual(groups[('scenario_family', 'variant_id')]['incomplete_records'], 2)
        self.assertEqual(result['relationships'][0]['groups_with_multiple_targets'], 1)
        self.assertEqual(rows, before)

    def test_text_and_label_do_not_affect_metadata_results(self):
        row = dict(incident_id='i', scenario_family='f', variant_id=None, workload='w', source_id='s')
        self.assertEqual(summarize_metadata([row]),
                         summarize_metadata([dict(row, text=object(), label=object())]))


if __name__ == '__main__':
    unittest.main()
