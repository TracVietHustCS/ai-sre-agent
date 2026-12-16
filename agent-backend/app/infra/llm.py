"""Chỗ DUY NHẤT trong code tạo kết nối tới LLM.

Agent không biết Bedrock, Gemini hay Claude: nó chỉ gọi LiteLLM bằng API kiểu OpenAI với hai
"tên ảo" cheap và strong (xem infra/litellm/config.yaml). Đổi model = sửa config LiteLLM, không sửa file này.

Ba quy tắc rút ra từ đo đạc trên Bedrock (docs litellm-bedrock.md, mục 5):
1. max_tokens theo hạng: strong (gpt-oss-120b) là model reasoning, thiếu token thì trả về rỗng.
2. Structured output: luôn dùng strong + method="json_schema" (10/10), không dùng function_calling (8/10).
3. Không dùng tool_choice để ép gọi một tool: strong bỏ qua. Muốn chắc gọi tool nào thì chỉ bind đúng tool đó.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal, TypeVar

from langchain_openai import ChatOpenAI
from pydantic import BaseModel

Tier = Literal["cheap", "strong"]
T = TypeVar("T", bound=BaseModel)

DEFAULT_URL = "http://127.0.0.1:4000/v1"
MAX_TOKENS: dict[str, int] = {"cheap": 1024, "strong": 2048}   # strong cần chỗ cho phần "suy nghĩ"
TIMEOUT_S = 90


class LLMConfigError(RuntimeError):
    """Thiếu cấu hình để gọi LiteLLM."""


def _settings() -> tuple[str, str]:
    url = os.environ.get("LITELLM_URL", DEFAULT_URL)
    key = os.environ.get("LITELLM_MASTER_KEY", "")
    if not key:
        raise LLMConfigError(
            "LITELLM_MASTER_KEY is not set. Load it first, e.g.: set -a; . infra/.env; set +a")
    return url, key


@lru_cache(maxsize=8)
def get_model(tier: Tier = "strong", temperature: float = 0.0) -> ChatOpenAI:
    """Model chat trỏ vào LiteLLM. Cache lại để dùng chung một kết nối HTTP cho cả tiến trình."""
    if tier not in MAX_TOKENS:
        raise ValueError(f"unknown tier {tier!r}; use 'cheap' or 'strong'")
    url, key = _settings()
    return ChatOpenAI(
        model=tier,                       # tên ảo trong LiteLLM, không phải tên model thật
        base_url=url,
        api_key=key,
        temperature=temperature,          # 0: cùng đầu vào → câu trả lời ổn định, dễ so sánh khi eval
        max_tokens=MAX_TOKENS[tier],
        timeout=TIMEOUT_S,
        max_retries=1,                    # LiteLLM đã tự thử lại 2 lần; thử thêm nhiều ở đây sẽ nhân lên
    )


def structured(schema: type[T], include_raw: bool = False):
    """Model trả về đúng một object Pydantic schema. Luôn dùng strong + json_schema (quy tắc 2).

    include_raw=True: trả {"raw": AIMessage, "parsed": object|None, "parsing_error": lỗi|None}
    để đếm token và xử lý trường hợp model trả JSON sai thay vì ném exception.
    """
    return get_model("strong").with_structured_output(schema, method="json_schema", include_raw=include_raw)


# Giá USD / 1 token, CHỈ để in ước tính trong script. Số thật xem ở LiteLLM UI (mục Logs).
PRICE_PER_TOKEN: dict[str, tuple[float, float]] = {
    "cheap": (0.035e-6, 0.14e-6),     # Nova Micro
    "strong": (0.15e-6, 0.60e-6),     # gpt-oss-120b
}


def estimate_cost(tier: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = PRICE_PER_TOKEN.get(tier, (0.0, 0.0))
    return input_tokens * pin + output_tokens * pout
