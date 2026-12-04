"""OpenAI 兼容的 chat/completions 客户端，纯标准库。

任何 OpenAI 兼容的服务（智谱、DeepSeek、Moonshot、Ollama、vLLM……）
改配置里的 api_base 和 model 就能用。
"""

from __future__ import annotations

import contextlib
import json
import logging
import socket
import urllib.error
import urllib.request
from typing import Callable, List, Mapping, Optional

from deskling import USER_AGENT
from deskling.core import i18n
from deskling.core.config import AIConfig

log = logging.getLogger(__name__)

# HTTP 状态码 → 词条 key。错误会出现在气泡和「测试连接」里，文案随界面语言走。
_HTTP_HINTS = {
    400: "ai_http_400",
    401: "ai_http_401",
    403: "ai_http_403",
    404: "ai_http_404",
    408: "ai_http_408",
    413: "ai_http_413",
    429: "ai_http_429",
}


class AIError(Exception):
    """调 AI 失败。message 是给用户看的一句话（会出现在气泡里）。"""

    def __init__(
        self, message: str, *, kind: str = "network", status: Optional[int] = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind  # network / http / protocol / empty
        self.status = status


def http_error(code: int) -> AIError:
    hint = _HTTP_HINTS.get(code)
    if code >= 500 and hint is None:
        hint = "ai_server_busy"
    if hint is None:
        hint = "ai_server_error"
    return AIError(
        i18n.tr("ai_http_error", hint=i18n.tr(hint), code=code), kind="http", status=code
    )


def chat_completion(
    ai: AIConfig,
    messages: List[Mapping],
    *,
    temperature: float = 0.8,
    max_tokens: int = 300,
    opener: Callable = urllib.request.urlopen,
) -> str:
    """发一轮对话，返回 assistant 的文本。失败抛 AIError。

    messages 是 OpenAI 格式的列表：[{"role": "system"|"user"|"assistant", "content": "..."}]。
    ai 传 AIConfig 或整个 AppConfig 都行。
    """
    ai = getattr(ai, "ai", ai)  # 传进来整个 AppConfig 时取它的 ai 段
    payload = {
        "model": ai.model,
        "messages": list(messages),
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    payload.update(ai.extra_body)
    req = urllib.request.Request(
        ai.api_base,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + ai.api_key,
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with opener(req, timeout=ai.timeout_sec) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        detail = ""
        with contextlib.suppress(Exception):  # 错误响应体读不出来就算了
            detail = e.read()[:300].decode("utf-8", "replace")
        err = http_error(e.code)
        log.warning("AI 请求失败 HTTP %d (%s %s): %s", e.code, ai.api_base, ai.model, detail)
        raise err from None
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as e:
        reason = getattr(e, "reason", None) or e
        if isinstance(reason, socket.timeout) or isinstance(e, (TimeoutError, socket.timeout)):
            message = i18n.tr("ai_timeout")
        else:
            message = i18n.tr("ai_network_error", reason=str(reason))[:60]
        log.warning("AI 请求失败: %r", e)
        raise AIError(message, kind="network") from None
    try:
        data = json.loads(raw.decode("utf-8"))
        text = data["choices"][0]["message"].get("content")
        if not str(text or "").strip():
            # 思考型模型可能把 content 让给了思考过程，从 reasoning_content 里捞
            text = data["choices"][0]["message"].get("reasoning_content")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        log.warning("AI 返回的内容看不懂: %r", raw[:300])
        raise AIError(i18n.tr("ai_bad_reply"), kind="protocol") from None
    text = str(text or "").strip()
    if not text:
        raise AIError(i18n.tr("ai_empty_reply"), kind="empty")
    return text
