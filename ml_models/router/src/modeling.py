"""Fixed local classifier and Router pipelines. No network operations."""
import inspect
import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler
from src.features import FEATURE_COLUMNS, normalize_text


def normalize_texts(texts):
    if isinstance(texts, (str, bytes)):
        raise ValueError('Expected a text batch')
    return [normalize_text(t) for t in texts]


def logistic(max_iter, seed, class_weight=None):
    parameters = dict(solver='lbfgs', max_iter=max_iter, random_state=seed, class_weight=class_weight)
    if 'alpha' in inspect.signature(LogisticRegression).parameters:
        parameters.update(alpha=1.0, l1_ratio=0.0)
    else:
        parameters.update(C=1.0, penalty='l2')
    return LogisticRegression(**parameters)


def classifier_pipeline():
    # Same fixed text normalization / TF-IDF / LR formula as classifier D-008.
    return Pipeline([
        ('normalize', FunctionTransformer(normalize_texts, validate=False)),
        ('tfidf', TfidfVectorizer(ngram_range=(1, 2), min_df=1, lowercase=True)),
        ('classifier', logistic(1000, 0, 'balanced')),
    ])


def feature_matrix(records, columns):
    if not set(columns) <= set(FEATURE_COLUMNS):
        raise ValueError('Non-feature field requested')
    return np.array([[r.get(k) if r.get(k) is not None else np.nan for k in columns] for r in records], dtype=object)


def router_pipeline(records):
    # Selection uses training records only. Required evidence never silently dropped.
    columns = [k for k in FEATURE_COLUMNS if any(r.get(k) is not None for r in records)]
    if not {'classifier_label', 'classifier_confidence', 'n_error_patterns', 'has_explicit_error'} <= set(columns):
        raise ValueError('Missing mandatory routing features')
    categorical = [columns.index('classifier_label')]
    numerical = [i for i, k in enumerate(columns) if k != 'classifier_label']
    preprocessor = ColumnTransformer([
        ('categorical', Pipeline([('imputer', SimpleImputer(strategy='most_frequent')),
                                 ('onehot', OneHotEncoder(handle_unknown='ignore'))]), categorical),
        ('numeric', Pipeline([('imputer', SimpleImputer(strategy='median', add_indicator=True)),
                             ('scale', StandardScaler())]), numerical),
    ])
    return Pipeline([('preprocessor', preprocessor), ('router', logistic(2000, 42))]), columns


def positive_probability(model, matrix):
    classes = list(model.classes_)
    if classes != [0, 1]:
        raise ValueError('Router requires both target classes 0 and 1')
    return model.predict_proba(matrix)[:, classes.index(1)]
