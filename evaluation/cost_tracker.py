"""
成本采集（Day 25）

一次调用要同时记录：模型、输入/输出 Token、延迟、成本。
- 有真实 usage 时直接用（OpenAI 兼容接口）
- 没有 usage 时按文本估算，并标记 token_source=estimated，避免把估算值伪装成真实计费
"""
import math
import time
from dataclasses import dataclass

# 各模型价格（元 / 1K tokens，示例值，按实际账单调整）
MODEL_PRICE = {
    "gpt-4o-mini": {"input": 0.0011, "output": 0.0044},
    "gpt-4o": {"input": 0.018, "output": 0.072},
    "deepseek-chat": {"input": 0.001, "output": 0.002},
}


def estimate_tokens(text: str) -> int:
    """粗略估算 Token：中文按 1 字 1 Token，非中文按 4 字符 1 Token"""
    if not text:
        return 0
    cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    other = len(text) - cjk
    return max(1, cjk + math.ceil(other / 4))


def _usage_value(usage, *names):
    """兼容 dict 与对象两种 usage 结构"""
    if usage is None:
        return None
    for name in names:
        value = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
        if value is not None:
            return int(value)
    return None


@dataclass
class CostRecord:
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    token_source: str = "usage"        # usage / estimated

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def cost(self) -> float:
        price = MODEL_PRICE.get(self.model, {"input": 0, "output": 0})
        return (self.input_tokens / 1000 * price["input"]
                + self.output_tokens / 1000 * price["output"])

    def to_dict(self) -> dict:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "latency_ms": self.latency_ms,
            "cost": round(self.cost, 6),
            "token_source": self.token_source,
        }


def record_generation(model: str, prompt_text: str, answer: str,
                      latency_ms: int, usage=None) -> CostRecord:
    """记录一次生成：优先真实 usage，没有则估算并标记"""
    input_tokens = _usage_value(usage, "prompt_tokens", "input_tokens")
    output_tokens = _usage_value(usage, "completion_tokens", "output_tokens")
    if input_tokens is None or output_tokens is None:
        return CostRecord(
            model=model,
            input_tokens=estimate_tokens(prompt_text),
            output_tokens=estimate_tokens(answer),
            latency_ms=int(latency_ms),
            token_source="estimated",
        )
    return CostRecord(model, input_tokens, output_tokens, int(latency_ms), "usage")


def _response_text(resp) -> str:
    if isinstance(resp, str):
        return resp
    if isinstance(resp, dict):
        return str(resp.get("answer") or resp.get("content") or "")
    return str(getattr(resp, "content", "") or "")


def measure_call(func, *args, **kwargs):
    """包装一次 LLM 调用，返回 (结果, CostRecord)；无 usage 时 Token 记 0"""
    start = time.perf_counter()
    resp = func(*args, **kwargs)
    latency_ms = int((time.perf_counter() - start) * 1000)

    usage = getattr(resp, "usage", None)
    if usage is None and isinstance(resp, dict):
        usage = resp.get("usage")
    model = getattr(resp, "model", None)
    if not model and isinstance(resp, dict):
        model = resp.get("model")
    model = model or "unknown"

    input_tokens = _usage_value(usage, "prompt_tokens", "input_tokens") or 0
    output_tokens = _usage_value(usage, "completion_tokens", "output_tokens") or 0
    if input_tokens == 0 and output_tokens == 0 and _response_text(resp):
        record = record_generation(model, "", _response_text(resp), latency_ms)
    else:
        record = CostRecord(model, input_tokens, output_tokens, latency_ms)
    return resp, record


def price_models() -> list:
    """可用于矩阵对比的模型列表"""
    return list(MODEL_PRICE.keys())
