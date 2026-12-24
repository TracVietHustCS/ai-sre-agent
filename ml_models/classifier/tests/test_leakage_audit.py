import copy
import unittest

from src.leakage_audit import screen


def row(text, incident, label='L'):
    return dict(text=text, incident_id=incident, label=label, scenario_family='f',
                variant_id=None, workload='w', source_id='s')


class LeakageAuditTests(unittest.TestCase):
    def test_cross_incident_duplicates_and_conflicts_without_mutation(self):
        rows = [row('pod failed', 'i1'), row('pod failed', 'i1'),
                row('pod failed', 'i2', 'OTHER'), row('pod  failed', 'i3')]
        before = copy.deepcopy(rows)
        report = screen(rows)
        self.assertEqual(report['exact_text']['cross_incident_clusters'], 1)
        self.assertEqual(report['exact_text']['records_in_cross_incident_clusters'], 3)
        self.assertEqual(report['exact_text']['conflicting_label_clusters'], 1)
        self.assertEqual(report['whitespace_text']['records_in_cross_incident_clusters'], 4)
        self.assertEqual(report['similarity']['cross_incident_pairs_checked'], 5)
        self.assertEqual(sum(report['similarity']['score_histogram'].values()), 5)
        self.assertEqual(rows, before)

    def test_same_incident_excluded_and_markers_only_flags(self):
        rows = [row('answer: L', 'i'), row('answer: L', 'i')]
        report = screen(rows)
        self.assertEqual(report['exact_text']['cross_incident_clusters'], 0)
        self.assertEqual(report['similarity']['cross_incident_pairs_checked'], 0)
        self.assertEqual(report['text_flags']['own_label_literal_records'], [1, 2])
        self.assertEqual(report['text_flags']['answer_heading_records'], [1, 2])

    def test_similarity_ranking_and_no_raw_text_in_report(self):
        rows = [row('pod crashed with error', 'i1'), row('pod crashed with timeout', 'i2'),
                row('unrelated message', 'i3')]
        report = screen(rows, top_n=1)
        pair = report['similarity']['top_nonidentical_pairs'][0]
        self.assertEqual(pair['records'], [1, 2])
        self.assertEqual(pair['jaccard_token_bigrams'], 0.5)
        self.assertNotIn('pod crashed', str(report))


if __name__ == '__main__':
    unittest.main()
