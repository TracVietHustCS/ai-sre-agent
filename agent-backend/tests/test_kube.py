"""Test kube.py không cần cluster: giả lập config và ApiException."""
import json
from unittest.mock import patch

from kubernetes import config
from kubernetes.client.rest import ApiException

from app.tools import kube as k


def test_friendly_error_404():
    exc = ApiException(status=404, reason="Not Found")
    exc.body = json.dumps({"message": 'pods "web-x" not found'})
    assert k.friendly_error(exc) == 'Error 404 Not Found: pods "web-x" not found'


def test_friendly_error_403_adds_rbac_hint():
    exc = ApiException(status=403, reason="Forbidden")
    exc.body = json.dumps({"message": "nodes is forbidden"})
    out = k.friendly_error(exc)
    assert out.startswith("Error 403 Forbidden: nodes is forbidden")
    assert "RBAC" in out


def test_friendly_error_generic():
    assert k.friendly_error(ValueError("bad")) == "Error ValueError: bad"


def test_truncate():
    assert k.truncate("abc", 10) == "abc"
    out = k.truncate("x" * 50, 10)
    assert out.startswith("x" * 10) and "40 more chars" in out


def test_falls_back_to_kubeconfig_when_not_in_cluster():
    kc = k.KubeClients()
    with patch.object(config, "load_incluster_config", side_effect=config.ConfigException("no sa")), \
         patch.object(config, "load_kube_config") as load_kc:
        _ = kc.core
    load_kc.assert_called_once()
    assert kc.source == "kubeconfig"


def test_prefers_in_cluster():
    kc = k.KubeClients()
    with patch.object(config, "load_incluster_config") as load_ic, \
         patch.object(config, "load_kube_config") as load_kc:
        _ = kc.apps
        _ = kc.core                       # lần hai không kết nối lại
    load_ic.assert_called_once()
    load_kc.assert_not_called()
    assert kc.source == "in-cluster"
