"""Three-class difficulty training/inference; no Cheap/Strong policy implied."""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import joblib
import numpy as np
from sklearn.metrics import classification_report, confusion_matrix, accuracy_score, f1_score
from threadpoolctl import threadpool_limits
from src.features import classifier_features
from src.modeling import classifier_pipeline, feature_matrix, router_pipeline
from src.splitting import cv_folds
from src.train import digest, write_json, fit_checked, oof_classifier, text_features

CLASSES = ['easy', 'medium', 'hard']
SOURCE_KEYS = ['text','label','source_id','incident_id','scenario_family','variant_id','workload']
DIFFICULTY_WEIGHTS = {'easy': .95, 'medium': .65, 'hard': .10}


def routing_from_difficulty(probabilities, threshold=.8):
    if set(probabilities) != set(DIFFICULTY_WEIGHTS):
        raise ValueError('Expected easy/medium/hard probabilities')
    values = np.array(list(probabilities.values()),dtype=float)
    if not np.isfinite(values).all() or np.any(values<0) or np.any(values>1) or not np.isclose(values.sum(),1,atol=1e-8):
        raise ValueError('Invalid difficulty probabilities')
    if not np.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError('Invalid routing threshold')
    score=sum(float(probabilities[k])*weight for k,weight in DIFFICULTY_WEIGHTS.items())
    return {'router_score':score,'router_threshold':threshold,
            'model_tier':'cheap' if score>=threshold else 'strong',
            'routing_method':'difficulty_weighted_heuristic',
            'weights':dict(DIFFICULTY_WEIGHTS)}


def load_dataset(path):
    rows = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(rows,list) or not rows:
        raise ValueError('Expected nonempty JSON array')
    if len({r['source_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate source_id')
    for r in rows:
        if r.get('difficulty') not in CLASSES or r.get('split') not in ('train','validation'):
            raise ValueError('Invalid difficulty or development split')
    return rows


def fit_difficulty(features, labels):
    if set(labels) != set(CLASSES):
        raise ValueError('Training requires all three difficulty classes')
    model, columns = router_pipeline(features)
    warn = fit_checked(model, feature_matrix(features,columns), labels)
    return model, columns, warn


def score(y, pred):
    report = classification_report(y,pred,labels=CLASSES,output_dict=True,zero_division=0)
    for label in CLASSES:
        if not sum(v==label for v in y):
            report[label]['recall'] = None
        if not sum(v==label for v in pred):
            report[label]['precision'] = None
    return {'accuracy':float(accuracy_score(y,pred)),
            'macro_f1_fixed_3_classes':float(f1_score(y,pred,labels=CLASSES,average='macro',zero_division=0)),
            'class_order':CLASSES,'confusion_matrix':confusion_matrix(y,pred,labels=CLASSES).tolist(),
            'per_class':{k:report[k] for k in CLASSES},
            'missing_true_classes':[k for k in CLASSES if k not in set(y)]}


def predict_difficulty(text, model_dir):
    from src.features import extract_text_features
    directory=Path(model_dir)
    meta=json.loads((directory/'manifest.json').read_text())
    for filename,key in [('difficulty_router.pkl','router_sha256'),('classifier_train_only.joblib','classifier_sha256')]:
        if digest(directory/filename)!=meta[key]: raise ValueError('Artifact hash mismatch')
    classifier=joblib.load(directory/'classifier_train_only.joblib')
    model=joblib.load(directory/'difficulty_router.pkl')
    values,_=extract_text_features(text)
    values.update(classifier_features(list(classifier.classes_),classifier.predict_proba([text])[0]))
    probs=model.predict_proba(feature_matrix([values],meta['feature_columns']))[0]
    probabilities={str(k):float(v) for k,v in zip(model.classes_,probs)}
    return {'difficulty':str(model.classes_[int(np.argmax(probs))]),
            'probabilities':probabilities, **routing_from_difficulty(probabilities)}


def run(dataset,run_id):
    if not run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in run_id):
        raise ValueError('Invalid run ID')
    out=Path('results')/run_id; models=Path('models')/run_id
    if out.exists() or models.exists(): raise FileExistsError('Use new run directories')
    out.mkdir(parents=True); models.mkdir(parents=True)
    source_hash=digest(dataset)
    try:
        rows=load_dataset(dataset)
        origin=Path(dataset).parent
        original=json.loads((origin/'router_dataset.json').read_text(encoding='utf-8'))
        by_id={r['source_id']:r for r in original}
        assert set(by_id)=={r['source_id'] for r in rows}
        for r in rows:
            assert all(r[k]==v for k,v in by_id[r['source_id']].items())
        manifest=json.loads((origin/'split_manifest.json').read_text())
        lookup={r['source_id']:r for r in manifest}
        train=[r for r in rows if r['split']=='train']; valid=[r for r in rows if r['split']=='validation']
        groups=[lookup[r['source_id']]['group'] for r in train]
        assert not set(groups)&{lookup[r['source_id']]['group'] for r in valid}
        raw=[{k:r[k] for k in SOURCE_KEYS} for r in train]
        extracted,_=text_features(raw)
        y=[r['difficulty'] for r in train]
        config={'decision':'D-008','target':'difficulty','classes':CLASSES,'dataset_sha256':source_hash,
                'split_sha256':digest(origin/'split_manifest.json'),'seed':42,'folds':5,
                'model':'fixed L2 LogisticRegression C=1, max_iter=2000, no weights',
                'counts':{s:dict(Counter(r['difficulty'] for r in rows if r['split']==s)) for s in ['train','validation']},
                'test':'locked; not accessed','annotation_limit':'AI graded, not empirically verified; 71 evidence issues retained as annotation-only',
                'source_hashes':{p.name:digest(p) for p in Path('src').glob('*.py')}}
        write_json(out/'config.json',config)
        cv_predictions=[]; provenance=[]; fold_reports=[]
        with threadpool_limits(limits=1):
            for fold,(fit,pred) in enumerate(cv_folds(y,groups),1):
                fit_rows=[raw[i] for i in fit]; pred_rows=[raw[i] for i in pred]
                features,inner=oof_classifier(fit_rows,[groups[i] for i in fit],[extracted[i] for i in fit])
                classifier=classifier_pipeline()
                fit_checked(classifier,[r['text'] for r in fit_rows],[r['label'] for r in fit_rows])
                pp=classifier.predict_proba([r['text'] for r in pred_rows])
                pred_features=[{**extracted[i],**classifier_features(list(classifier.classes_),p)} for i,p in zip(pred,pp)]
                model,columns,warn=fit_difficulty(features,[y[i] for i in fit])
                probabilities=model.predict_proba(feature_matrix(pred_features,columns))
                predictions=model.classes_[np.argmax(probabilities,axis=1)]
                fold_reports.append({'fold':fold,'warnings':warn,'metrics':score([y[i] for i in pred],list(predictions))})
                for i,label,p in zip(pred,predictions,probabilities):
                    cv_predictions.append({'source_id':train[i]['source_id'],'fold':fold,'true':y[i],'predicted':str(label),
                                           'probabilities':{str(k):float(v) for k,v in zip(model.classes_,p)}})
                provenance.append({'fold':fold,'fit_ids':[train[i]['source_id'] for i in fit],
                                   'predict_ids':[train[i]['source_id'] for i in pred],'inner_classifier_folds':inner})
                write_json(out/'cv_provenance.json',provenance)
                print(f'Difficulty nested CV {fold}/5 completed',flush=True)
            model,columns,warn=fit_difficulty(train,y)
            predictions=list(model.predict(feature_matrix(valid,columns)))
            probs=model.predict_proba(feature_matrix(valid,columns))
            joblib.dump(model,models/'difficulty_router.pkl')
            restored=joblib.load(models/'difficulty_router.pkl')
            np.testing.assert_allclose(probs,restored.predict_proba(feature_matrix(valid,columns)),atol=1e-12,rtol=0)
        # Match classifier features already present in the supplied dataset.
        previous=Path('models')/origin.name
        previous_meta=json.loads((previous/'manifest.json').read_text())
        clfpath=previous/'classifier_train_only.joblib'
        assert digest(clfpath)==previous_meta['classifier_sha256']
        clf=joblib.load(clfpath)
        np.testing.assert_allclose(clf.predict_proba([r['text'] for r in valid]).max(axis=1),[r['classifier_confidence'] for r in valid],atol=1e-12,rtol=0)
        shutil.copy2(clfpath,models/'classifier_train_only.joblib')
        metrics={'validation':score([r['difficulty'] for r in valid],predictions),
                 'nested_cv':score([r['true'] for r in cv_predictions],[r['predicted'] for r in cv_predictions]),'folds':fold_reports}
        write_json(out/'metrics.json',metrics); write_json(out/'cv_predictions.json',cv_predictions)
        write_json(out/'validation_predictions.json',[{'source_id':r['source_id'],'true':r['difficulty'],'predicted':str(label),
                   'probabilities':{str(k):float(v) for k,v in zip(model.classes_,p)}} for r,label,p in zip(valid,predictions,probs)])
        write_json(models/'manifest.json',{'target':'difficulty','classes':list(model.classes_),'feature_columns':columns,
                   'router_sha256':digest(models/'difficulty_router.pkl'),'classifier_sha256':digest(models/'classifier_train_only.joblib'),
                   'dataset_sha256':source_hash,'routing_policy':{'method':'difficulty_weighted_heuristic','weights':DIFFICULTY_WEIGHTS,'threshold':.8},'warnings':warn})
        assert digest(dataset)==source_hash
        write_json(out/'run_status.json',{'status':'completed','source_unchanged':True,'test_accessed':False})
        (out/'summary.md').write_text('# Difficulty Router training\n\nTarget: difficulty (easy/medium/hard). Fixed multiclass Logistic Regression; 5-fold nested group CV.\n\n'
            +json.dumps(metrics,indent=2)+'\n\nValidation has no hard samples, so hard recall is undefined there. Annotation evidence issues are retained but excluded from X. Labels are AI estimates. No Cheap/Strong routing mapping or 0.8 decision policy is applied to this three-class output. Source/test unchanged.\n',encoding='utf-8')
        print(json.dumps({'validation':metrics['validation'],'nested_cv':metrics['nested_cv']},indent=2))
    except BaseException as exc:
        write_json(out/'run_status.json',{'status':'failed','error':str(exc)})
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,required=True);parser.add_argument('--run-id',required=True)
    args=parser.parse_args();run(args.dataset,args.run_id)
