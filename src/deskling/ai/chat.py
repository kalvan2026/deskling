"""AI 对话：把用户的话交给大模型，拿回一句台词和一个动作。"""

from __future__ import annotations

import json
import logging
import re
from typing import Callable, List, Mapping, Optional

from PySide6.QtCore import QThread, Signal

from deskling.ai.client import AIError, chat_completion
from deskling.behavior.sim import ACTIONS
from deskling.core import i18n
from deskling.core.config import AIConfig, AppConfig

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "你是一只住在用户电脑桌面上的桌宠：{role}。{persona}"
    "{context}"
    "用户会向你提问或下达指令。你必须只输出一个 JSON 对象，格式："
    '{{"say": "...", "action": "..."}}，不要输出任何其他内容。\n'
    "say：用第一人称口吻回复，不超过{reply_chars}个字，语气可爱俏皮，可带波浪号或颜文字；\n"
    "action：从以下动作中选择一个：\n"
    "- walk=去散步  sleep=睡觉  wake=醒来  jump=跳一下  dance=跳舞\n"
    "- hearts=比心卖萌  come=走到鼠标旁  idle=原地待着  none=不动作\n"
    "用户提问就正常回答(say 是答案)，用户下指令就执行对应动作并回应。"
    '示例：用户说「去散步」→ {{"say": "好嘞，散步去咯~", "action": "walk"}}；'
    '用户问「1+1」→ {{"say": "等于2呀，考我呢~", "action": "none"}}。'
)


def parse_ai_reply(text: str, reply_chars: int = 100) -> tuple:
    """解析 LLM 回复 -> (say, action)。回复应为 {"say": "...", "action": "..."}。

    不是 JSON 时退化为原文第一行；action 不认识时按 none 处理。
    say 截到 reply_chars 个字符，和提示词里的字数要求是同一个配置。
    """
    m = re.search(r"\{[\s\S]*\}", text)
    say, action, ok = "", "none", False
    if m:
        try:
            obj = json.loads(m.group(0))
            say = str(obj.get("say") or "").strip()
            action = str(obj.get("action") or "none").strip().lower()
            ok = True
        except ValueError:
            pass
    if not say:
        if ok:  # JSON 正常但漏了 say
            say = "……"
        else:  # 完全不是 JSON → 退化为原文第一行
            first = text.strip().splitlines()[0] if text.strip() else ""
            say = first[:reply_chars]
    if action not in ACTIONS:
        action = "none"
    return say[:reply_chars] or "……", action


def build_system_prompt(
    role: str, persona: str = "", reply_chars: int = 100, context: str = ""
) -> str:
    """拼系统提示词。``context`` 是此刻的处境（它怎么称呼主人、现在什么心情），
    由调用方给；不给就是原来那段提示词，一个字都不差。"""
    return SYSTEM_PROMPT.format(
        role=role,
        persona=(persona + "\n") if persona else "",
        context=(context + "\n") if context else "",
        reply_chars=reply_chars,
    )


class AIWorker(QThread):
    """后台线程调用 LLM，避免卡住界面。"""

    reply_ready = Signal(str, str)  # say, action
    failed = Signal(str)

    def __init__(
        self,
        ai: AIConfig,
        history: List[Mapping],
        user_text: str,
        role: str,
        persona: str = "",
        parent=None,
        context: str = "",
    ) -> None:
        super().__init__(parent)
        self.ai = ai
        self.history = list(history)  # [{"role", "content"}, ...]
        self.user_text = user_text
        self.role = role
        self.persona = persona
        self.context = context

    def run(self) -> None:
        if not self.ai.configured:
            self.failed.emit(i18n.tr("chat_not_configured"))
            return
        messages = [
            {
                "role": "system",
                "content": build_system_prompt(
                    self.role,
                    self.persona,
                    self.ai.reply_max_chars,
                    self.context,
                ),
            }
        ]
        messages += self.history[-Conversation.CONTEXT_TURNS :]
        messages.append({"role": "user", "content": self.user_text})
        try:
            text = chat_completion(
                self.ai, messages, temperature=0.8, max_tokens=self.ai.effective_max_tokens
            )
            self.reply_ready.emit(*parse_ai_reply(text, self.ai.reply_max_chars))
        except AIError as e:
            self.failed.emit(e.message[:60])
        except Exception as e:  # noqa: BLE001 - 兜底：任何异常都变成一句提示
            log.exception("AI 对话出错")
            self.failed.emit(i18n.tr("chat_error", detail=str(e))[:60])


class Conversation:
    """多轮对话：维护上下文，后台调模型。同一时间只进行一轮。"""

    CONTEXT_TURNS = 12  # 带给模型的历史条数
    MAX_HISTORY = 16  # 最多记住的历史条数

    def __init__(
        self,
        config: AppConfig,
        role_name: Callable[[], str],
        persona: Callable[[], str] = lambda: "",
        context: Callable[[], str] = lambda: "",
    ) -> None:
        """
        ``context`` 每次提问时现取一段处境（怎么称呼主人、此刻的心情），
        拼进系统提示词；默认不给，提示词和从前一样。
        """
        self.config = config
        self._role_name = role_name
        self._persona = persona
        self._context = context
        self.history: List[dict] = []
        self.busy = False
        self.on_reply: Optional[Callable[[str, str], None]] = None
        self.on_fail: Optional[Callable[[str], None]] = None
        # 你说的话要不要记下来（记忆提取）。在主线程里同步调用，必须很快；
        # 它出错只记日志，绝不影响这一轮对话
        self.on_ask: Optional[Callable[[str], None]] = None
        self._worker: Optional[AIWorker] = None

    @property
    def configured(self) -> bool:
        return self.config.ai.configured

    def ask(self, text: str) -> bool:
        """发起一轮提问。空话、正忙着、没配 Key 时返回 False。"""
        text = (text or "").strip()
        if not text or self.busy:
            return False
        if not self.configured:
            if self.on_fail:
                self.on_fail(i18n.tr("chat_not_configured"))
            return False
        self.busy = True
        if self.on_ask is not None:
            try:
                self.on_ask(text)
            except Exception:  # noqa: BLE001 - 记不住也不能耽误对话
                log.debug("记忆提取出错", exc_info=True)
        self.history.append({"role": "user", "content": text[:500]})
        worker = AIWorker(
            self.config.ai,
            self.history[:-1],
            text,
            self._role_name(),
            self._persona(),
            context=self._context(),
        )
        worker.reply_ready.connect(self._on_reply)
        worker.failed.connect(self._on_fail)
        self._worker = worker
        worker.start()
        return True

    def _on_reply(self, say: str, action: str) -> None:
        self.busy = False
        self.history.append(
            {
                "role": "assistant",
                "content": json.dumps({"say": say, "action": action}, ensure_ascii=False),
            }
        )
        if len(self.history) > self.MAX_HISTORY:
            self.history = self.history[-self.MAX_HISTORY :]
        if self.on_reply:
            self.on_reply(say, action)

    def _on_fail(self, message: str) -> None:
        self.busy = False
        if self.on_fail:
            self.on_fail(message)

    def shutdown(self, timeout_ms: int = 1500) -> None:
        """退出前等后台线程收尾，避免 QThread 还在跑就被销毁。"""
        worker, self._worker = self._worker, None
        if worker is not None and worker.isRunning():
            worker.wait(timeout_ms)
