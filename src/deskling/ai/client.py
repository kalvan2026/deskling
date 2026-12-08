"""OpenAI 兼容的 chat/completions 客户端，纯标准库，不引任何官方 SDK。

任何 OpenAI 兼容的服务（智谱、DeepSeek、Moonshot、通义千问、OpenAI，或者在自己电脑上
跑的 Ollama、LM Studio）改配置里的服务商、地址和模型就能用。客户端只有这一份：
哪家和哪家不一样的地方，全写在下面几张表里（哪些请求体字段只对某一家有意义、
本地服务上同一个状态码是什么意思、认得的网络异常怎么说）。

出错时抛的 :class:`AIError` 带着一句给人看的话（走 i18n，跟着界面语言换），
末尾带上是哪家，方便几家里挑错的时候对上号。
"""

from __future__ import annotations

import contextlib
import http.client
import json
import logging
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Callable, List, Mapping, Optional
from urllib.parse import urlsplit, urlunsplit

from deskling import USER_AGENT
from deskling.ai import providers
from deskling.core import i18n
from deskling.core.config import AIConfig, is_placeholder

log = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 60  # 给人看的一句话最多这么长（气泡里放得下）
MIN_WHERE_CHARS = 6  # 「是哪家」挤不下这么长就整个不带，别留半截
MAX_WHERE_CHARS = 24
MAX_REASON_CHARS = 24
WHERE_SEPARATOR = " · "  # 提示和「是哪家」之间的那个点，标点不走翻译
PING_MESSAGE = "你好"  # 「测试连接」发出去的话
PING_MAX_TOKENS = 16  # 只验证通不通，回复的预算给到最小

# HTTP 状态码 → 词条 key。错误会出现在气泡和「测试连接」里，文案随界面语言走。
_HTTP_HINTS = {
    400: "ai_http_400",
    401: "ai_http_401",
    402: "ai_http_402",  # 余额不足（DeepSeek 用这个状态码）
    403: "ai_http_403",
    404: "ai_http_404",
    408: "ai_http_408",
    413: "ai_http_413",
    429: "ai_http_429",
}

# 本地服务（Ollama、LM Studio）上，同一个状态码往往是另一回事。
# 值是词条 key；写成 {发没发 Key: 词条 key} 的，按这次请求带没带 Authorization 来分。
_LOCAL_HINTS = {
    401: {True: "ai_local_401_key", False: "ai_local_401_need"},
    403: {False: "ai_local_401_need"},
    404: "ai_local_model_missing",
}

# 请求体里只对某一家有意义的字段：字段名 → 只认它的主机。别家多半不认识（轻则忽略，
# 重则 400），所以发给别家之前摘掉。智谱要显式关掉深度思考，不然思考会把回复的预算吃光。
VENDOR_ONLY_FIELDS = {"thinking": "bigmodel.cn"}

# 预设 id → 界面上叫它的名字（词条 key）。跟着预设表走，加一家就多一个 ai_provider_<id>。
_PROVIDER_NAMES = {p.id: "ai_provider_" + p.id for p in providers.PROVIDERS}

# 认得的网络异常 → 一小段原因，接在「网络出错了：」后面。异常自带的文字又长又像天书。
_REASON_HINTS = (
    (socket.gaierror, "DNS"),
    (ConnectionRefusedError, "connection refused"),
    (ConnectionResetError, "connection reset"),
    (ssl.SSLError, "SSL"),
    (http.client.HTTPException, "bad response"),
)


class AIError(Exception):
    """调 AI 失败。message 是给用户看的一句话（会出现在气泡里）。"""

    def __init__(
        self, message: str, *, kind: str = "network", status: Optional[int] = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind  # network / http / protocol / empty
        self.status = status


# ---------------------------------------------------------------- 哪家、带什么
def where_label(ai) -> str:
    """这条请求发往哪家，一句话里带在末尾用：预设里的名字，或者地址里的主机名。

    只看主机名（端口不是默认的才带上），不带路径和问号后面的东西，更不会带地址里
    填的用户名和密码。认不出来返回空串，调用方就不带这一截。
    """
    provider = providers.provider_for(getattr(ai, "api_base", None))
    name = _PROVIDER_NAMES.get(provider.id)
    if name:
        return i18n.tr(name)
    return _host_label(getattr(ai, "api_base", None))


def _host_label(url) -> str:
    """地址里的主机名（端口不是 80 / 443 时带上端口），认不出来给空串。"""
    host, port = _split_host(url)
    if not host:
        return ""
    if port and port not in (80, 443):
        host = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    return host[: MAX_WHERE_CHARS - 1] + "…" if len(host) > MAX_WHERE_CHARS else host


def _split_host(url) -> tuple:
    try:
        parts = urlsplit(str(url or ""))
        return (parts.hostname or "").lower(), parts.port
    except ValueError:  # 端口不是数字、IPv6 的括号没闭合
        return "", None


def sends_api_key(ai) -> bool:
    """这条请求带不带 ``Authorization``。

    本地模型（Ollama、LM Studio）不看 Key，空着的或者还是样例值的就不带——它们见到假的
    Bearer 有时候反而回 401。用户真填了一个 Key 就照发（有的本地网关要验）。
    网上的服务一律带。
    """
    return not providers.is_local(ai.api_base) or not is_placeholder(ai.api_key)


def extra_body_for(ai) -> dict:
    """随请求体一起发的额外字段：只留给认识它的那一家，见 :data:`VENDOR_ONLY_FIELDS`。"""
    extra = dict(getattr(ai, "extra_body", None) or {})
    host, _ = _split_host(ai.api_base)
    for field, owner in VENDOR_ONLY_FIELDS.items():
        if field in extra and not (host == owner or host.endswith("." + owner)):
            del extra[field]
    return extra


# ---------------------------------------------------------------- 错误
def _hint_key(code: int, ai: Optional[AIConfig], key_sent: bool) -> str:
    """状态码 → 提示的词条 key。先按通用的查，本地服务上有更准的说法就用它的。"""
    hint = _HTTP_HINTS.get(code)
    if hint is None and code >= 500:
        hint = "ai_server_busy"
    if ai is not None and providers.is_local(ai.api_base):
        special = _LOCAL_HINTS.get(code)
        if isinstance(special, dict):
            special = special.get(key_sent)
        hint = special or hint
    return hint or "ai_server_error"


def _compose(message: str, where: str = "") -> str:
    """把「是哪家」接在提示后面：``请求太频繁，等会儿再试（HTTP 429） · DeepSeek``。

    整句不超过 :data:`MAX_MESSAGE_CHARS`：挤不下就把「哪家」截短，实在放不下就不带。
    提示本身不动。
    """
    if not where:
        return message[:MAX_MESSAGE_CHARS]
    room = MAX_MESSAGE_CHARS - len(message) - len(WHERE_SEPARATOR)
    if room < MIN_WHERE_CHARS:
        return message[:MAX_MESSAGE_CHARS]
    if len(where) > room:
        where = where[: room - 1] + "…"
    return (message + WHERE_SEPARATOR + where)[:MAX_MESSAGE_CHARS]


def http_error(code: int, ai: Optional[AIConfig] = None, *, key_sent: bool = True) -> AIError:
    """HTTP 状态码 → 一句给人看的提示。

    给了 ``ai`` 就按它是本地还是网上的服务挑更准的说法，末尾带上是哪家；
    ``key_sent`` 是这次请求有没有带 ``Authorization``（本地服务回 401 时两种情况话不一样）。
    """
    hint = i18n.tr("ai_http_error", hint=i18n.tr(_hint_key(code, ai, key_sent)), code=code)
    return AIError(
        _compose(hint, where_label(ai) if ai is not None else ""), kind="http", status=code
    )


def _network_error(error: BaseException, where: str = "", *, local: bool = False) -> AIError:
    """连不上、超时这类异常 → 一句提示。本地服务的话说得更具体（没开、还在加载）。"""
    reason = getattr(error, "reason", None) or error
    timed_out = isinstance(reason, socket.timeout) or isinstance(
        error, (TimeoutError, socket.timeout)
    )
    if timed_out:
        key = "ai_local_timeout" if local else "ai_timeout"
    elif local:
        key = "ai_local_unreachable"
    else:
        return AIError(
            _compose(i18n.tr("ai_network_error", reason=_reason_text(reason)), where),
            kind="network",
        )
    return AIError(_compose(i18n.tr(key), where), kind="network")


def _reason_text(reason: BaseException) -> str:
    for kind, text in _REASON_HINTS:
        if isinstance(reason, kind):
            return text
    text = getattr(reason, "strerror", None) or str(reason) or type(reason).__name__
    return " ".join(str(text).split())[:MAX_REASON_CHARS]


def _scrub(text: str, secret) -> str:
    """写日志之前把 Key 换掉：服务商的报错有时候会把它带回来。"""
    key = str(secret or "")
    return text.replace(key, "***") if key else text


def _safe_url(url) -> str:
    """写进日志的地址：不带你可能填在里面的用户名、密码和问号后面的东西。"""
    try:
        parts = urlsplit(str(url or ""))
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return "<地址不合法>"
    host = parts.hostname or ""
    return urlunsplit(
        (parts.scheme, f"[{host}]{port}" if ":" in host else host + port, parts.path, "", "")
    )


# ---------------------------------------------------------------- 发请求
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
    where = where_label(ai)
    key_sent = sends_api_key(ai)
    payload = {
        "model": ai.model,
        "messages": list(messages),
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    payload.update(extra_body_for(ai))
    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    if key_sent:
        headers["Authorization"] = "Bearer " + str(ai.api_key)
    try:
        req = urllib.request.Request(
            ai.api_base,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
        )
    except ValueError:  # 地址不像网址：没写协议、没有主机、IPv6 的括号没闭合
        raise AIError(_compose(i18n.tr("ai_bad_url"), where), kind="network") from None
    try:
        with opener(req, timeout=ai.timeout_sec) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        detail = ""
        with contextlib.suppress(Exception):  # 错误响应体读不出来就算了
            detail = e.read()[:300].decode("utf-8", "replace")
        log.warning(
            "AI 请求失败 HTTP %d (%s, %s): %s",
            e.code,
            _safe_url(ai.api_base),
            ai.model,
            _scrub(detail, ai.api_key),
        )
        raise http_error(e.code, ai, key_sent=key_sent) from None
    except (
        urllib.error.URLError,
        TimeoutError,
        socket.timeout,
        OSError,
        http.client.HTTPException,
    ) as e:
        # 连不上、断开、超时都算网络问题。HTTPException 是对方答了、但答的不是 HTTP
        # （端口上跑着别的服务），它不是 OSError 的子类，得单独列出来
        log.warning("AI 请求失败 (%s): %r", _safe_url(ai.api_base), e)
        raise _network_error(e, where, local=providers.is_local(ai.api_base)) from None
    try:
        data = json.loads(raw.decode("utf-8"))
        text = data["choices"][0]["message"].get("content")
        if not str(text or "").strip():
            # 思考型模型可能把 content 让给了思考过程，从 reasoning_content 里捞
            text = data["choices"][0]["message"].get("reasoning_content")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        log.warning("AI 返回的内容看不懂: %r", raw[:300])
        raise AIError(_compose(i18n.tr("ai_bad_reply"), where), kind="protocol") from None
    text = str(text or "").strip()
    if not text:
        raise AIError(_compose(i18n.tr("ai_empty_reply"), where), kind="empty")
    return text


def test_connection(ai: AIConfig, *, opener: Callable = urllib.request.urlopen) -> str:
    """试一下这条路通不通：发一句很短的「你好」，回来是一句给人看的结果。

    成功：「连上了：glm-4-flash（智谱），320 毫秒」。失败抛 :class:`AIError`，说法和
    对话时一模一样。服务器应答了、只是一个字没说（思考型模型把这点预算全花在了思考上）
    或者回的内容不认识，也算连上了——这里只验证链路，不展示回复。
    不看 ``ai.enabled``：这是主人在设置里亲手点的「测试连接」。
    """
    ai = getattr(ai, "ai", ai)
    started = time.perf_counter()
    try:
        chat_completion(
            ai,
            [{"role": "user", "content": PING_MESSAGE}],
            temperature=0.0,
            max_tokens=PING_MAX_TOKENS,
            opener=opener,
        )
    except AIError as e:
        if e.kind not in ("empty", "protocol"):
            raise
    ms = max(0, round((time.perf_counter() - started) * 1000))
    where = where_label(ai)
    model = str(ai.model or "").strip() or i18n.tr("ai_test_no_model")
    label = i18n.tr("ai_test_ok_at", model=model, where=where) if where else model
    return i18n.tr("ai_test_ok", model=label, ms=ms)
