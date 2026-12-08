"""服务商预设：几家常见的大模型服务商，和在自己电脑上跑的本地模型。

每家都是 OpenAI 兼容的 ``/chat/completions`` 接口，所以客户端只有一份（``ai/client.py``），
差别只在地址、默认的模型、要不要 Key。这里只是一张表，不发请求、不联网。

地址和模型名以各家文档为准；设置里选一家，只是把这几样填进去，用户随时可以改。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import urlsplit

CUSTOM = "custom"  # 地址和哪家预设都对不上


@dataclass(frozen=True)
class Provider:
    id: str
    base_url: str
    model: str
    local: bool = False  # 本地模型：请求不出这台电脑，也不要求 Key


PROVIDERS: Tuple[Provider, ...] = (
    Provider("zhipu", "https://open.bigmodel.cn/api/paas/v4/chat/completions", "glm-4-flash"),
    Provider("deepseek", "https://api.deepseek.com/v1/chat/completions", "deepseek-chat"),
    Provider("moonshot", "https://api.moonshot.cn/v1/chat/completions", "moonshot-v1-8k"),
    Provider(
        "qwen",
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "qwen-turbo",
    ),
    Provider("openai", "https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
    Provider("ollama", "http://127.0.0.1:11434/v1/chat/completions", "qwen2.5:3b", local=True),
    Provider("lmstudio", "http://127.0.0.1:1234/v1/chat/completions", "", local=True),
)

PROVIDER_IDS = tuple(p.id for p in PROVIDERS) + (CUSTOM,)
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]", "::1", "0.0.0.0")


def provider_by_id(provider_id) -> Optional[Provider]:
    """预设里的那一家；不认识（或者写的是 custom）返回 None。"""
    for provider in PROVIDERS:
        if provider.id == provider_id:
            return provider
    return None


def is_local(base_url: str) -> bool:
    """这个地址是不是指向本机。是的话请求不出这台电脑，Key 可以不填。"""
    try:
        host = (urlsplit(str(base_url or "")).hostname or "").lower()
    except ValueError:  # 畸形的地址：当作不是本地，老实要 Key
        return False
    return host in LOCAL_HOSTS


def provider_for(base_url: str) -> Provider:
    """一个地址属于哪家预设。对不上就返回一个「自定义」的占位（地址原样带着）。"""
    text = str(base_url or "").strip().rstrip("/")
    for provider in PROVIDERS:
        if text == provider.base_url.rstrip("/"):
            return provider
    if text and is_local(text):
        # 本地模型换了个端口（或者写在别的回环地址上）：还是本地的，只是不认识是哪一家
        return Provider(CUSTOM, text, "", local=True)
    return Provider(CUSTOM, text, "")
