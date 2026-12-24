import unittest
from src.difficulty import fit_difficulty, score, routing_from_difficulty
from src.modeling import feature_matrix


class DifficultyTests(unittest.TestCase):
    def test_weighted_policy(self):
        result=routing_from_difficulty({'easy':.8,'medium':.15,'hard':.05})
        self.assertAlmostEqual(result['router_score'],.8625)
        self.assertEqual(result['model_tier'],'cheap')
        result=routing_from_difficulty({'easy':.2,'medium':.7,'hard':.1})
        self.assertAlmostEqual(result['router_score'],.655)
        self.assertEqual(result['model_tier'],'strong')
        self.assertEqual(routing_from_difficulty({'easy':.5,'medium':.5,'hard':0})['model_tier'],'cheap')
        with self.assertRaises(ValueError):
            routing_from_difficulty({'easy':1,'medium':1,'hard':0})

    def test_three_class_target_and_feature_boundary(self):
        rows=[]; labels=[]
        for i in range(30):
            label=['easy','medium','hard'][i%3]
            rows.append(dict(classifier_label='X',classifier_confidence=.6,
                             n_error_patterns=i%3,has_explicit_error=True,
                             difficulty=label,difficulty_reason='answer',routing_label=1))
            labels.append(label)
        model,columns,_=fit_difficulty(rows,labels)
        self.assertEqual(set(model.classes_),set(labels))
        self.assertFalse(set(columns)&{'difficulty','difficulty_reason','routing_label'})
        self.assertEqual(model.predict_proba(feature_matrix(rows,columns)).shape,(30,3))

    def test_missing_validation_class_is_explicit(self):
        report=score(['easy','medium'],['easy','medium'])
        self.assertEqual(report['missing_true_classes'],['hard'])
        self.assertIsNone(report['per_class']['hard']['recall'])


if __name__=='__main__': unittest.main()
