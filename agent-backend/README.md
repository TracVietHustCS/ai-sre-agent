# Backend: classifier → router → LLM

`POST /api/query` runs the existing graph. ML routing is enabled by default:

1. `route()` uses supplied `incident_text`, or collects a Kubernetes snapshot for the target workload (pod status, events filtered by pod UID, and bounded crash logs).
2. `app/infra/ml.py` loads the V5 Issue Classifier, derives Router features from its probabilities, and applies the existing evidence routing rule (or optional ML proxy). The Router artifact and its paired historical classifier remain unchanged.
3. The result is stored in `AgentState.router_tier`. `diagnose()` passes the snapshot to ReAct and calls the existing LiteLLM client with `cheap` or `strong`.
4. Structured Diagnosis and Proposal still use `strong`. Approval, apply and verify follow the existing graph.

No HTTP service is added between classifier and router. Missing context/artifacts, ambiguous targets, or inference errors choose `strong` with an explicit fallback reason. A classifier label is a prediction, not a verified diagnosis.

## Run

From the repository root, on the configured Linux/WSL Kubernetes environment:

```bash
bash scripts/start.sh agent
```

The script installs backend requirements (including ML runtime dependencies). For a separately managed Python environment, install `agent-backend/requirements.txt`, then start `uvicorn app.main:app` from `agent-backend`. Set `KUBECONFIG`, `LITELLM_URL`, and `LITELLM_MASTER_KEY`; `DATABASE_URL` is optional for local development.

The Compose `agent` profile mounts `ml_models/router` and `ml_models/classifier` read-only at `/opt/ml/router` and `/opt/ml/classifier`. When running the backend image alone, mount both folders and set their root variables.

| Variable | Default | Meaning |
|---|---|---|
| `ML_ROUTING_ENABLED` | `1` | Set `0` for fixed-tier baseline |
| `ML_ROUTER_MODE` | `rule` | Exact evidence policy; `ml` uses the fitted imitation router |
| `ML_ROUTER_ROOT` | Repository `ml_models/router` | Router source and model root |
| `ML_CLASSIFIER_ROOT` | Repository `ml_models/classifier` | V5 classifier source and model root |
| `ML_MODEL_DIRECTORY` | `<root>/models/2026-12-25_evidence_risk_v1` | Trusted artifact directory |
| `DEFAULT_TIER` | `strong` | Used only when ML routing is disabled |

The `ml` proxy was fitted with the Router's historical paired classifier. Its probabilities and routing agreement have not been validated with V5 features; use `rule` for the documented evidence policy.

The V5 classifier is cached after its first successful load per worker. Restart the backend after replacing artifacts. Both model artifacts require the Python package name `src`; the adapter temporarily loads the classifier package and restores the Router package.

## API example

Create a fault in the test cluster, then ask the backend to collect its evidence:

```bash
kubectl apply -f scenarios/02-badimage/break.yaml
# Wait until svc-02 reports ErrImagePull / ImagePullBackOff.
curl http://127.0.0.1:8000/api/query \
  -H 'Content-Type: application/json' \
  -d '{"thread_id":"ml-demo-1","query":"Investigate and fix svc-02","namespace":"demo","target_deployment":"svc-02"}'
```

Alternatively supply `incident_text` (maximum 24,000 characters) containing pre-fix describe/events/logs. This skips the routing snapshot collection; the LLM may still read the cluster to investigate. Do not include `expected.yaml`, `fix.yaml`, or ground-truth labels in the text.

Both new fields are optional. Existing dashboard calls still work: the collector matches an exact pod/deployment name in the query, or uses the sole pod in the namespace. An ambiguous selection falls back to Strong so ReAct can investigate.

The response's `ai_context` includes `classifier_label`, `classifier_confidence`, `confidence_margin`, `risk_score`, `model_strong_probability`, `router_tier`, `routing_method`, and `routing_reason`. `router_score` remains a compatibility alias for the rule's `risk_score`; it is not the probability that Cheap succeeds. In `ml` mode, the chosen tier comes from `model_strong_probability`.

## Evaluation

`python -m eval.run_eval --runs 1 --no-judge --config-name routed-rule` from the repository root passes `target_deployment` to the backend and records the initial routing decision in CSV. This runs live scenarios and automatically approves proposed fixes in the test namespace. `--config-name` labels output only; select the routing configuration in the backend environment before starting it.

For a fixed-tier comparison, start the backend with `ML_ROUTING_ENABLED=0 DEFAULT_TIER=cheap` (or `strong`). `--no-judge` skips the judge model, not the agent's LLM calls.

Offline tests, from `agent-backend`:

```bash
python -m pytest tests -q
```

These use fake cluster/LLM responses plus a smoke test with the actual bundled artifacts. They do not call Bedrock or modify a cluster.

From the repository root, `python scripts/test_model_scenarios.py` runs the V5 classifier and Router on the 30 scenario failure-signal summaries and writes `eval/results/v5_scenarios_offline.csv`. These short summaries are not live pod snapshots, so label matches in that report are not an accuracy estimate.
