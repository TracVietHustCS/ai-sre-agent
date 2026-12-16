"""llm.py: cấu hình đúng, không cần LiteLLM thật (chỉ kiểm tra request sẽ gửi đi)."""
import pytest
from pydantic import BaseModel

from app.infra import llm


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-test")
    monkeypatch.delenv("LITELLM_URL", raising=False)
    llm.get_model.cache_clear()
    yield
    llm.get_model.cache_clear()


def test_tiers_point_to_litellm_with_their_token_budget():
    for tier, budget in (("cheap", 1024), ("strong", 2048)):
        m = llm.get_model(tier)
        assert m.model_name == tier
        assert m.openai_api_base == "http://127.0.0.1:4000/v1"
        payload = m._get_request_payload([("user", "hi")])
        assert payload["model"] == tier and payload["temperature"] == 0
        assert payload["max_completion_tokens"] == budget


def test_url_from_env(monkeypatch):
    monkeypatch.setenv("LITELLM_URL", "http://litellm:4000/v1")
    assert llm.get_model("cheap").openai_api_base == "http://litellm:4000/v1"


def test_missing_key_gives_clear_error(monkeypatch):
    monkeypatch.delenv("LITELLM_MASTER_KEY")
    with pytest.raises(llm.LLMConfigError, match="LITELLM_MASTER_KEY"):
        llm.get_model("cheap")


def test_unknown_tier_rejected():
    with pytest.raises(ValueError):
        llm.get_model("medium")


def test_model_is_cached():
    assert llm.get_model("cheap") is llm.get_model("cheap")


def test_structured_uses_strong_and_json_schema(monkeypatch):
    seen = {}

    def spy(self, schema, **kw):
        seen.update(model=self.model_name, **kw)
        return "runnable"

    monkeypatch.setattr(type(llm.get_model("strong")), "with_structured_output", spy)

    class D(BaseModel):
        x: str

    assert llm.structured(D) == "runnable"
    assert seen["model"] == "strong" and seen["method"] == "json_schema"


def test_cost_estimate():
    assert llm.estimate_cost("strong", 1_000_000, 1_000_000) == pytest.approx(0.75)
