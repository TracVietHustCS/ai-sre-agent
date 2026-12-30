# Detector metrics schema

The exporter emits timestamp (Unix seconds), 13 numeric features in FEATURES order,
and an optional label: NORMAL or ANOMALY. CSV is the default; JSON emits an array.

```bash
cd ml_models/anomaly_detector
python -m src.export_metrics --minutes 60 --format json --label NORMAL > data/normal.json
python -m src.export_metrics --minutes 60 --label ANOMALY > data/anomaly.csv
```

Features are aggregated across the demo shop-api workload, not one row per pod.
CPU is cores, memory is MiB (bytes / 1048576), network throughput is bytes/second.
Latency is seconds; disk timing rates are seconds/second. Rates use a 1-minute window.
req_rate and latency_avg use the same measured request histogram count/sum.
memory_failure_rate uses container_memory_failcnt: memory limit charge failures,
not a general count of every possible memory error or OOM kill.

Missing or non-finite metrics remain null in JSON and empty in CSV, never zero.
cAdvisor availability depends on the host/cgroup configuration; memory failcnt,
network errors/drops and filesystem timing counters must be checked on the live cluster.
The supplied queries are candidates until validated against that cluster.
No label is inferred from metrics. --label assigns one label to the entire exported interval.

The baseline is a statistical rule using historical deviations, not a trained ML artifact.
Its old error_pct/redis_up rules were removed; it examines increases in all 13 features.
Models trained on the old schema must be retrained or replaced before using these inputs.
