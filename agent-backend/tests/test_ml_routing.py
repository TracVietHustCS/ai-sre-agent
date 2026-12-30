"""Real artifact smoke test plus routing/LLM handoff without network or cluster writes."""
from unittest.mock import MagicMock

import pytest
from kubernetes import client as k

from app.agent import nodes, react
from app.agent.state import fresh_case
from app.infra.ml import _load_classifier, classifier_root, predict_incident
from app.tools import context

TEXT = 'Events:\n  Warning Failed Failed to pull image "nginx:bad": manifest unknown'


def test_bundled_artifacts_predict_both_modes(monkeypatch):
    monkeypatch.delenv("ML_MODEL_DIRECTORY", raising=False)
    monkeypatch.delenv("ML_ROUTER_ROOT", raising=False)
    monkeypatch.delenv("ML_CLASSIFIER_ROOT", raising=False)
    model = _load_classifier(classifier_root() / "models" / "2026-12-30_grouped_v5_r2" / "classifier.joblib",
                             classifier_root() / "src")
    probabilities = model.predict_proba([TEXT])[0]
    expected_label = str(model.classes_[probabilities.argmax()])
    assert len(model.classes_) == 15
    for mode in ("rule", "ml"):
        monkeypatch.setenv("ML_ROUTER_MODE", mode)
        result = predict_incident(TEXT)
        assert result["routing_method"] != "fallback", result
        assert result["model_tier"] in ("cheap", "strong")
        assert 0 <= result["classifier_confidence"] <= 1
        assert 0 <= result["risk_score"] <= 1
        assert result["classifier_label"] == expected_label
        assert result["classifier_confidence"] == pytest.approx(float(probabilities.max()))
        if mode == "ml":
            assert 0 <= result["model_strong_probability"] <= 1


def test_route_runs_once_and_diagnose_receives_context(fake, monkeypatch):
    monkeypatch.setenv("ML_ROUTING_ENABLED", "1")
    predict = MagicMock(return_value={"model_tier": "cheap", "routing_method": "evidence_risk_heuristic_v1",
                                     "classifier_label": "IMAGE_NOT_FOUND", "classifier_confidence": .9, "risk_score": .1})
    collect = MagicMock(return_value=TEXT)
    monkeypatch.setattr(nodes, "predict_incident", predict)
    monkeypatch.setattr(nodes, "collect_context", collect)
    state = fresh_case("Investigate svc-02", "demo", "svc-02")
    state.update(nodes.route(state))
    predict.assert_called_once_with(TEXT)
    collect.assert_called_once_with("demo", "Investigate svc-02", "svc-02")
    run = MagicMock(return_value=react.ReactResult())
    monkeypatch.setattr(nodes, "run_react", run)
    nodes.diagnose(state)
    assert run.call_args.args[1] == "cheap"
    assert TEXT in run.call_args.args[0]
    assert "svc-02" in run.call_args.args[0]
    assert TEXT in fake.prompts["Diagnosis"][0][-1].content


def test_supplied_context_skips_collection(fake, monkeypatch):
    monkeypatch.setenv("ML_ROUTING_ENABLED", "1")
    monkeypatch.setattr(nodes, "collect_context", MagicMock(side_effect=AssertionError("must not collect")))
    predict = MagicMock(return_value={"model_tier": "strong", "routing_method": "test"})
    monkeypatch.setattr(nodes, "predict_incident", predict)
    nodes.route(fresh_case("investigate", "demo", incident_text=TEXT))
    predict.assert_called_once_with(TEXT)


@pytest.mark.parametrize("failure", ["context", "model"])
def test_failure_routes_strong_even_with_cheap_default(fake, monkeypatch, failure):
    monkeypatch.setenv("ML_ROUTING_ENABLED", "1")
    monkeypatch.setattr(nodes, "collect_context", MagicMock(return_value=TEXT, side_effect=RuntimeError("cluster down") if failure == "context" else None))
    monkeypatch.setattr(nodes, "predict_incident", MagicMock(side_effect=RuntimeError("model unavailable")))
    result = nodes.route(fresh_case("investigate", "demo"))
    assert result["router_tier"] == "strong"
    assert result["routing_method"] == "fallback"


def test_missing_artifact_falls_back(monkeypatch, tmp_path):
    monkeypatch.setenv("ML_MODEL_DIRECTORY", str(tmp_path))
    result = predict_incident(TEXT)
    assert result["model_tier"] == "strong"
    assert result["routing_method"] == "fallback"


def test_missing_v5_classifier_falls_back(monkeypatch, tmp_path):
    monkeypatch.setenv("ML_CLASSIFIER_ROOT", str(tmp_path))
    result = predict_incident(TEXT)
    assert result["model_tier"] == "strong"
    assert result["routing_method"] == "fallback"


def _pod(name="svc-02-abc", uid="uid-1"):
    return k.V1Pod(metadata=k.V1ObjectMeta(name=name, uid=uid),
                   spec=k.V1PodSpec(containers=[k.V1Container(name="app", image="nginx:bad")]),
                   status=k.V1PodStatus(phase="Pending"))


def test_collector_uses_target_selector_and_pod_uid(fake):
    fake.core.list_namespaced_pod.return_value = k.V1PodList(items=[_pod()])
    fake.core.list_namespaced_event.return_value = k.CoreV1EventList(items=[
        k.CoreV1Event(metadata=k.V1ObjectMeta(name="e"), involved_object=k.V1ObjectReference(uid="uid-1"),
                      type="Warning", reason="Failed", message="Failed to pull image: manifest unknown")
    ])
    context.kube.apps.read_namespaced_deployment.return_value = k.V1Deployment(
        spec=k.V1DeploymentSpec(selector=k.V1LabelSelector(match_labels={"app": "svc-02"}),
                               template=k.V1PodTemplateSpec()))
    text = context.collect_context("demo", "investigate", "svc-02")
    assert "manifest unknown" in text
    assert fake.core.list_namespaced_pod.call_args.kwargs["label_selector"] == "app=svc-02"
    assert fake.core.list_namespaced_event.call_args.kwargs["field_selector"] == "involvedObject.uid=uid-1"


def test_ambiguous_target_does_not_mix_workloads(fake):
    fake.core.list_namespaced_pod.return_value = k.V1PodList(items=[_pod(), _pod("other", "uid-2")])
    context.kube.apps.list_namespaced_deployment.return_value = k.V1DeploymentList(items=[])
    with pytest.raises(ValueError, match="ambiguous"):
        context.collect_context("demo", "fix a pod")
    fake.core.list_namespaced_event.assert_not_called()


def test_new_case_clears_routing_context():
    state = fresh_case("new", "demo")
    assert state["incident_text"] == "" and state["routing_method"] is None
    assert state["risk_score"] is None and state["target_deployment"] is None
