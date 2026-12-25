"""模型适配层：OpenAI Chat Completions 兼容接口的唯一出口。

复用 genai-mindmap 的配置口径与调用契约（见其 backend/app/generation/service.py）：
  - 环境变量 ``MINDMAP_LLM_MODE`` / ``MINDMAP_LLM_BASE_URL`` /
    ``MINDMAP_LLM_API_KEY`` / ``MINDMAP_LLM_MODEL`` / ``MINDMAP_LLM_MODEL_DEEP``
  - 页面「模型服务」设置落本地文件，逐字段回落环境变量（改完立即生效、不重启）
  - 请求体 ``{model, messages:[system,user], temperature:0.2, max_tokens}``，
    POST 到 ``{base_url}/chat/completions``，读 ``choices[0].message.content``

独立成文件是为了可替换：三段式生成、预算、引用核验都在 generator.py，
它们不该因为换模型服务商而改一行。只用标准库 urllib，不引入 httpx/openai 依赖。
"""
from __future__ import annotations

import json
import os
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

# ---- 与 genai-mindmap 同名的环境变量（换机器只照抄变量名，不照抄值） ----
MODE_ENV = "MINDMAP_LLM_MODE"            # demo | model
BASE_ENV = "MINDMAP_LLM_BASE_URL"
KEY_ENV = "MINDMAP_LLM_API_KEY"
MODEL_ENV = "MINDMAP_LLM_MODEL"
DEEP_ENV = "MINDMAP_LLM_MODEL_DEEP"

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SETTINGS_FILE = DATA_DIR / "model_settings.json"

# 与参考仓库同口径：单次响应上限 2MB，慢速档一轮带多支展开可能超过一分钟。
MAX_RESPONSE_BYTES = 2_000_000
DEFAULT_TIMEOUT = 600.0
DEFAULT_MAX_TOKENS = 8192

_MODELS_HINT = ("需要 Chat Completions 兼容的**文本**模型端点，"
                "例如 https://api.deepseek.com 、https://dashscope.aliyuncs.com/compatible-mode/v1 "
                "或任意 OpenAI 兼容网关；图片/视频专用模型不能用于导图生成")


class ModelNotConfigured(Exception):
    """缺模型配置：下一步是去把配置填上，而不是重试。"""


class ModelCallError(Exception):
    """模型调用失败（网络、鉴权、额度、响应不合法），带可读文案。"""


@dataclass
class ModelConfig:
    mode: str = "demo"
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    deep_model: str = ""
    source: str = "env"       # settings | env

    @property
    def configured(self) -> bool:
        """真跑模型四要素：mode=model + base_url + api_key + model。"""
        return self.mode == "model" and bool(self.base_url and self.api_key and self.model)


def _read_settings() -> dict[str, str]:
    try:
        d = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return {k: str(v) for k, v in d.items() if isinstance(v, (str, int, float))}
    except (OSError, ValueError):
        return {}


def resolve() -> ModelConfig:
    """配置回落顺序只有一份实现：页面设置 → 环境变量 → 空。

    刻意不缓存：一次生成有 3–5 次调用，每次多读一行本地文件是「改完立即生效」的代价。
    """
    s = _read_settings()
    env = os.environ
    return ModelConfig(
        mode=(s.get("mode") or env.get(MODE_ENV) or "demo").strip().lower(),
        base_url=(s.get("base_url") or env.get(BASE_ENV) or "").strip().rstrip("/"),
        api_key=(s.get("api_key") or env.get(KEY_ENV) or "").strip(),
        model=(s.get("model") or env.get(MODEL_ENV) or "").strip(),
        deep_model=(s.get("deep_model") or env.get(DEEP_ENV) or "").strip(),
        source="settings" if s else "env",
    )


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 10:
        return key[:2] + "****"
    return f"{key[:6]}****{key[-4:]}"


def status() -> dict[str, Any]:
    """给前端的状态：密钥只回打码值。"""
    c = resolve()
    return {
        "configured": c.configured,
        "mode": c.mode,
        "online": c.configured,
        "base_url": c.base_url,
        "model": c.model,
        "deep_model": c.deep_model,
        "api_key_masked": _mask(c.api_key),
        "source": c.source,
        "env_names": [MODE_ENV, BASE_ENV, KEY_ENV, MODEL_ENV, DEEP_ENV],
        "hint": ("模型已配置，AI 生成可用" if c.configured else
                 f"未配置模型：AI 生成不可用，仍可用本地规则解析。{_MODELS_HINT}"),
    }


def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    """保存页面「模型服务」设置；api_key 留空表示沿用已有值。"""
    old = _read_settings()
    merged = dict(old)
    for k in ("mode", "base_url", "model", "deep_model"):
        if k in payload and payload[k] is not None:
            merged[k] = str(payload[k]).strip()
    if payload.get("api_key"):
        merged["api_key"] = str(payload["api_key"]).strip()
    merged.setdefault("mode", "model" if merged.get("api_key") else "demo")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    return status()


def clear_settings() -> dict[str, Any]:
    """清掉页面设置，回落到环境变量。"""
    try:
        SETTINGS_FILE.unlink()
    except FileNotFoundError:
        pass
    return status()


def _friendly_http_error(code: int, body: str) -> str:
    detail = ""
    try:
        d = json.loads(body)
        detail = str((d.get("error") or {}).get("message") or d.get("message") or "")[:300]
    except ValueError:
        detail = body[:200]
    base = {
        400: "请求被拒绝（400）：常见原因是模型名不对或 max_tokens 超出该服务商上限",
        401: "鉴权失败（401）：API Key 无效或已过期",
        403: "无权限（403）：Key 没有该模型的调用权限",
        404: "端点不存在（404）：检查 Base URL 是否要以 /v1 结尾、模型名是否正确",
        408: "模型超时（408）：可稍后重试或换更快的模型",
        429: "额度/限流（429）：免费额度用完或触发速率限制",
        500: "模型服务端错误（500）",
        502: "网关错误（502）",
        503: "模型服务暂不可用（503）",
    }.get(code, f"模型服务返回 HTTP {code}")
    return f"{base}{'：' + detail if detail else ''}"


def chat(system: str, user: str, *, max_tokens: int = DEFAULT_MAX_TOKENS,
         deep: bool = False, timeout: float = DEFAULT_TIMEOUT,
         messages: list[dict] | None = None) -> str:
    """一次模型调用，返回 choices[0].message.content 原文。

    ``messages`` 供多轮对话直接传整段历史（含刷新过的 system[0]）；不传时
    仍是单轮 [system, user]，三段式生成等调用方一行都不用改。

    ``deep`` 走 ``MINDMAP_LLM_MODEL_DEEP``，与参考仓库的「深度思考」同口径：
    整条生成链用同一个模型名，不出现「选工具换了模型、写内容没换」。
    """
    c = resolve()
    if not c.configured:
        raise ModelNotConfigured(
            "缺模型配置：请在「模型服务」里填 Base URL / API Key / 模型名，"
            f"或设置环境变量 {BASE_ENV} / {KEY_ENV} / {MODEL_ENV} 并把 {MODE_ENV} 设为 model")
    model = (c.deep_model if (deep and c.deep_model) else c.model)
    body = json.dumps({
        "model": model,
        "messages": (messages if messages is not None else
                     [{"role": "system", "content": system},
                      {"role": "user", "content": user}]),
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        c.base_url + "/chat/completions", data=body, method="POST",
        headers={"Authorization": f"Bearer {c.api_key}",
                 "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        try:
            eb = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            eb = ""
        raise ModelCallError(_friendly_http_error(exc.code, eb)) from exc
    except OSError as exc:
        # URLError / ConnectionResetError / socket.timeout / TimeoutError 都是 OSError 子类：
        # 服务端中途断连也必须变成可读文案，不能让 ASGI 层抛出 500。
        raise ModelCallError(f"连不上模型服务：{exc}。检查 Base URL 与网络能否访问该端点") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ModelCallError("模型响应过大，已丢弃")
    try:
        data = json.loads(raw)
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ModelCallError("模型返回内容不合法：缺少 choices[0].message.content") from exc
    if not isinstance(content, str) or not content.strip():
        raise ModelCallError("模型返回了空内容")
    return content


def parse_model_json(text: str) -> Any:
    """容错解析模型输出的 JSON：去掉 ```json 围栏、截取首尾花括号、修尾随逗号。

    对应 genai-mindmap 的 ``parse_model_json``；导图 JSON 常被模型包在 Markdown 里，
    或在末尾多一个逗号，直接 json.loads 会把一次可用生成判成失败。
    """
    s = text.strip()
    s = re.sub(r"^```(?:json|JSON)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    s = s.strip()
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        start, end = s.find("["), s.rfind("]")
    if start < 0 or end <= start:
        raise ValueError("模型输出里找不到 JSON 对象")
    s = s[start:end + 1]
    try:
        return json.loads(s)
    except ValueError:
        fixed = re.sub(r",\s*([}\]])", r"\1", s)
        try:
            return json.loads(fixed)
        except ValueError as exc:
            raise ValueError(f"模型输出不是合法 JSON：{exc}") from exc


def chat_json(system: str, user: str, **kwargs: Any) -> Any:
    return parse_model_json(chat(system, user, **kwargs))


def test_connection() -> dict[str, Any]:
    """用一次极小的真实调用验证配置；不配时只回报状态，不偷偷发请求。"""
    c = resolve()
    if not c.configured:
        return {"ok": False, "message": "模型未配置，无法测试连接", **status()}
    try:
        reply = chat("你是一个连通性测试助手，只回答两个字。",
                     "请只回复：可用", max_tokens=16, timeout=30)
        return {"ok": True, "reply": reply.strip()[:40],
                "model": c.deep_model or c.model, **status()}
    except (ModelNotConfigured, ModelCallError) as exc:
        return {"ok": False, "message": str(exc), **status()}


def config_as_dict() -> dict[str, Any]:
    """给生成结果附带的模型元信息（绝不含明文密钥）。"""
    c = resolve()
    d = asdict(c)
    d["api_key"] = _mask(c.api_key)
    return d
