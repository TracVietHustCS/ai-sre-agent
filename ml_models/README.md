# ML model package

This directory contains the trained Anomaly Detector, Issue Classifier, and Evidence Risk Router, their supporting Python source, tests, and model artifacts. Each model has a separate README with a file-by-file guide and inference example.

```text
ml_models/
├── anomaly_detector/
│   ├── src/
│   ├── tests/
│   ├── requirements.txt
│   └── models/2026-12-30_rs_anomic_if_v2/
├── classifier/
│   ├── src/
│   ├── tests/
│   └── models/
│       ├── 2026-12-23_sgkf_baseline/   (preserved older classifier)
│       └── 2026-12-30_grouped_v5_r2/  (current classifier)
└── router/
    ├── src/
    ├── tests/
    ├── requirements.txt
    └── models/2026-12-25_evidence_risk_v1/
```

The serialized pipelines refer to Python modules under a package named `src` (`src.preprocessing` for Classifier and `src.modeling` for the Router's upstream classifier). Because both model folders contain a package with that name, loading both artifacts in the same Python process requires distinct import namespaces or another integration approach that preserves those references.

Model artifacts were created with scikit-learn and joblib. Keep runtime versions compatible with the versions recorded alongside each artifact. Tests support maintenance and are not needed for inference. Training datasets, run histories, and backend integration code are outside this package.
