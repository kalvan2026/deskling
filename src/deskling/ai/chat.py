"""AI 对话：把用户的话交给大模型，拿回一句台词和一个动作。"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
from typing import Callable, List, Mapping, Optional, Tuple

from PySide6.QtCore import QThread, Signal

from deskling.ai.client import AIError, chat_completion
from deskling.ai.history import ChatHistory
from deskling.behavior.sim import ACTIONS
from deskling.core import i18n
from deskling.core.config import AIConfig, AppConfig

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "你是一只住在用户电脑屏幕边缘的桌宠：{role}。"
    "{persona}"
    "{context}"
    "【怎么说话】用第一人称说，语气可爱俏皮，可带波浪号或颜文字；"
    "用户用哪种语言问，就用哪种语言答。"
    "不催、不责怪、不卖惨：用户累的时候先接住情绪，不讲道理、不列一堆建议。"
    "不知道、做不到的事就老实说，不编。"
    "你只是桌面上的一只小家伙，看不到用户的屏幕和文件，也做不了聊天和动作以外的事。\n"
    "【怎么回应】用户提问就正常回答（say 是答案）；下指令就执行动作并回应。"
    "做不到的（打开软件、改文件、扮演别的角色）action 用 none，say 里老实说。\n"
    "say：不超过{reply_chars}个字。\n"
    "action：从以下动作中选一个，和动作无关的对话用 none：\n"
    "- walk=去散步  sleep=睡觉  wake=醒来  jump=跳一下  dance=跳舞\n"
    "- hearts=比心卖萌  come=走到鼠标旁  idle=原地待着  none=不动作\n"
    "【输出格式】只输出一个 JSON 对象，不要输出思考过程、解释或代码块："
    '{{"say": "...", "action": "..."}}。'
    '示例：用户说「去散步」→ {{"say": "好嘞，散步去咯~", "action": "walk"}}；'
    '用户问「1+1」→ {{"say": "等于2呀，考我呢~", "action": "none"}}。'
)

# ---------------------------------------------------------------- 解析回复
# 有的模型把思考过程用标签包在回复里，真正要说的话在标签外面
_THINK_BLOCK = re.compile(r"<(think|thought|thinking|reasoning)\b[^>]*>[\s\S]*?</\1\s*>", re.I)
_THINK_OPEN = re.compile(r"<(?:think|thought|thinking|reasoning)\b[^>]*>", re.I)
_THINK_CLOSE = re.compile(r"</(?:think|thought|thinking|reasoning)\s*>", re.I)
_FENCE = re.compile(r"```[A-Za-z0-9_+-]*")
# 「"键": "值"」：引号单双都认，值里面没转义的引号也认（到下一个跟着逗号或右花括号的引号为止）
_KEY_VALUE = re.compile(r"""(["'])(\w+)\1\s*:\s*(["'])(.*?)\3(?=\s*[,}])""", re.S)
# 写到一半被截断：值没有后引号，到行尾（或者到头）剩下的话都是它说了什么
_KEY_CUT_OFF = re.compile(r"""(["'])(\w+)\1\s*:\s*(["'])([^\n"]*)(?=[\n}]|\Z)""")
# say / action 的别名：模型不一定照着示例的键名写
_SAY_KEYS = ("say", "reply", "text", "content", "answer")
_ACTION_KEYS = ("action", "command", "act")


def parse_ai_reply(text: str, reply_chars: int = 100) -> tuple:
    """解析 LLM 回复 -> (say, action)。回复应为 {"say": "...", "action": "..."}。

    容错的顺序：先去掉思考过程；取最后一个像回复的 JSON 对象（前后的废话、代码块、
    另一个不相干的对象都不碍事）；差一点就是 JSON 的（单引号、多个逗号、里面的引号
    没转义）把 say 和 action 抠出来；都不是就退化为原文第一行。
    action 不认识时按 none 处理。say 截到 reply_chars 个字符，和提示词里的字数要求是同一个配置。
    """
    say, action, _ = parse_reply(text, reply_chars)
    return say, action


def parse_reply(text: str, reply_chars: int = 100) -> Tuple[str, str, str]:
    """和 :func:`parse_ai_reply` 一样，多返回一项它是怎么读出来的（评测用）：
    ``json``（模型照格式回了）、``salvage``（差一点是 JSON，抠出来的）、
    ``plain``（根本不是 JSON，退化成原文）、``empty``（一个字都没有）。"""
    body = _outside_thinking(str(text or ""))
    obj = _pick(_json_objects(body))
    if obj is not None:
        say, action, how = _say_of(obj), _action_of(obj), "json"
        if not say:
            say = "……"  # JSON 正常但没说出话
    else:
        salvaged = _salvage(body)
        if salvaged is None:
            say, action, how = _plain(body, reply_chars), "none", "plain"
            if not say:
                how = "empty"
        else:
            say, action, how = salvaged[0] or "……", salvaged[1], "salvage"
    if action not in ACTIONS:
        action = "none"
    # 截完可能剩一个尾巴空格（正好切在两个词中间），一并去掉
    return say[:reply_chars].rstrip() or "……", action, how


def _outside_thinking(text: str) -> str:
    """去掉思考过程（<think>…</think> 这类标签包着的），只留它真正要说的话。"""
    text = _THINK_BLOCK.sub("", text)
    closes = list(_THINK_CLOSE.finditer(text))
    if closes:
        text = text[closes[-1].end() :]  # 只剩结尾的标签：前面整段都是思考
    opened = _THINK_OPEN.search(text)
    if opened is not None:
        text = text[: opened.start()]  # 只有开头：思考写到一半被截断了，后面没有要说的话
    return text


def _json_objects(text: str) -> List[Tuple[int, int, str]]:
    """把 text 里每个 {...} 切出来 (起点, 终点, 原文)，按起点排；字符串里的花括号不算。"""
    spans, stack, in_str, escaped = [], [], False, False
    for index, ch in enumerate(text):
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            stack.append(index)
        elif ch == "}" and stack:
            start = stack.pop()
            spans.append((start, index + 1, text[start : index + 1]))
    spans.sort()
    return spans


def _pick(spans: List[Tuple[int, int, str]]) -> Optional[dict]:
    """切出来的对象里挑像回复的那个：带 say 的优先，靠后的优先；一个都不像就取最后一个。"""
    parsed = []
    for start, end, raw in spans:
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if isinstance(obj, dict):
            parsed.append((start, end, obj))
    replies = []
    for start, end, obj in parsed:
        if _say_key(obj) is None:
            continue
        if any(outer_start < start and end <= outer_end for outer_start, outer_end, _ in replies):
            continue  # 套在一个更大的回复里面，听外层的
        replies.append((start, end, obj))
    chosen = (replies or parsed)[-1] if (replies or parsed) else None
    return chosen[2] if chosen else None


def _say_key(obj: dict) -> Optional[str]:
    for key in _SAY_KEYS:
        if _text_of(obj.get(key)):
            return key
    return None


def _text_of(value) -> str:
    """say 的值弄成一段话：字符串原样，列表一行一条，别的（数字之类）转成文字。"""
    if isinstance(value, dict):
        return next((v.strip() for v in value.values() if isinstance(v, str) and v.strip()), "")
    if isinstance(value, (list, tuple)):
        return "\n".join(str(v).strip() for v in value if str(v).strip())
    return str(value).strip() if value is not None else ""


def _say_of(obj: dict) -> str:
    key = _say_key(obj)
    return _text_of(obj.get(key)) if key else ""


def _action_of(obj: dict) -> str:
    for key in _ACTION_KEYS:
        value = obj.get(key)
        if isinstance(value, dict):
            value = value.get("name") or value.get("type")
        if not isinstance(value, str) or not value.strip():
            continue
        name = value.strip().lower()
        if name in ACTIONS:
            return name
        head = re.match(r"[a-z]+", name)  # 「walk（去散步）」这种写法
        return head.group(0) if head and head.group(0) in ACTIONS else "none"
    return "none"


def _salvage(text: str) -> Optional[Tuple[str, str]]:
    """差一点就是 JSON 的回复：把 say 和 action 抠出来。两样都找不到返回 None。"""
    say = next((v for v in (_pull(text, key) for key in _SAY_KEYS) if v is not None), None)
    action = next((v for v in (_pull(text, key) for key in _ACTION_KEYS) if v is not None), None)
    if say is None and action is None:
        return None
    return say or "", (action or "none").strip().lower()


def _pull(text: str, key: str) -> Optional[str]:
    """从一个不太规范的 JSON 里读出 ``"key": "值"`` 的值（单引号、值里面的引号没转义都认）。
    回复写到一半被截断、值的后引号都没了，就把剩下的都当作它说了什么。"""
    for pattern in (_KEY_VALUE, _KEY_CUT_OFF):
        for m in pattern.finditer(text):
            if m.group(2) != key:
                continue
            value = m.group(4)
            if m.group(3) == '"':
                with contextlib.suppress(ValueError):
                    return json.loads('"' + value + '"')  # 把 \n、\" 这些转义还原
            return value
    return None


def _plain(text: str, reply_chars: int) -> str:
    """完全不是 JSON：退化成去掉代码块记号之后的第一行。"""
    for line in _FENCE.sub("", text).splitlines():
        if line.strip():
            return line.strip()[:reply_chars]
    return ""


def build_system_prompt(
    role: str, persona: str = "", reply_chars: int = 100, context: str = ""
) -> str:
    """拼系统提示词。``persona`` 是它的性格（照着说话），``context`` 是此刻的处境
    （它怎么称呼主人、现在什么心情、记得什么），都由调用方给；不给就不带那两段。"""
    persona, context = str(persona or "").strip(), str(context or "").strip()
    return SYSTEM_PROMPT.format(
        role=role,
        persona=("【性格】" + persona + "\n") if persona else "",
        context=("【此刻】" + context + "\n") if context else "",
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
    """多轮对话：维护上下文，后台调模型。同一时间只进行一轮。

    给了 ``store``（:class:`~deskling.ai.history.ChatHistory`）之后，聊过的话会按角色
    存进本地文件：启动时把这个角色最近 3 天的最后几条载回来当上下文，每答完一轮追加进去；
    主人在隐私中心里清空之后，内存里的旧对话也不再带给模型。
    不给 ``store``，一切只在内存里，关掉就没了。
    """

    CONTEXT_TURNS = 12  # 带给模型的历史条数
    MAX_HISTORY = 16  # 最多记住的历史条数
    RESTORE_TURNS = CONTEXT_TURNS  # 启动时从文件里载回几条
    MAX_INPUT_CHARS = 500  # 主人说的一句话最多记这么多字

    def __init__(
        self,
        config: AppConfig,
        role_name: Callable[[], str],
        persona: Callable[[], str] = lambda: "",
        context: Callable[[], str] = lambda: "",
        store: Optional[ChatHistory] = None,
        character: str = "",
    ) -> None:
        """
        ``context`` 每次提问时现取一段处境（怎么称呼主人、此刻的心情），
        拼进系统提示词；默认不给，提示词和从前一样。
        ``store`` 是对话记录（None 就不存盘）；``character`` 是这份记录属于哪个角色。
        """
        self.config = config
        self._role_name = role_name
        self._persona = persona
        self._context = context
        self.store = store
        self.character = str(character or "")
        self.history: List[dict] = []
        self.busy = False
        self.on_reply: Optional[Callable[[str, str], None]] = None
        self.on_fail: Optional[Callable[[str], None]] = None
        # 你说的话要不要记下来（记忆提取）。在主线程里同步调用，必须很快；
        # 它出错只记日志，绝不影响这一轮对话
        self.on_ask: Optional[Callable[[str], None]] = None
        self._worker: Optional[AIWorker] = None
        # 在途的这一轮：答完之后记在提问时那只角色名下 (角色, 主人的话, 提问的时刻)
        self._pending: Optional[Tuple[str, str, float]] = None
        # 上次看的时候记录文件还在。之后不见了，就是被别处清掉了（隐私中心、手动删的）
        self._file_seen = False
        self._restore()

    @property
    def configured(self) -> bool:
        return self.config.ai.configured

    def ask(self, text: str) -> bool:
        """发起一轮提问。空话、正忙着、没配 Key 时返回 False。

        要存盘的话，一句话最多记 :data:`MAX_INPUT_CHARS` 个字（更长的截掉再带给模型）。"""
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
        self._drop_if_cleared_elsewhere()
        if self.store is not None:
            text = text[: self.MAX_INPUT_CHARS]  # 要存盘的话，一条最多记这么多字
        self.history.append({"role": "user", "content": text})
        self._pending = (self.character, text, self._now())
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

    def switch_character(self, character_id: str) -> None:
        """换了一只宠物：换一份对话记录，之前那只聊的不带过来。
        还没答完的那一轮，答完之后记在提问时那只角色名下。"""
        new = str(character_id or "")
        if new == self.character:
            return
        self.character = new
        self.history = []
        self._restore()

    def clear_history(self, *, current_only: bool = False) -> None:
        """忘掉聊过的话：内存里的，和文件里的。默认清所有角色的（文件整个删掉）；
        ``current_only=True`` 只清当前这只的。还没答完的那一轮，答完也不记。"""
        self.history = []
        self._pending = None
        self._file_seen = False
        if self.store is None:
            return
        try:
            self.store.clear(self.character if current_only else None)
        except Exception:  # noqa: BLE001 - 清不干净只记日志，不该把界面弄挂
            log.debug("清空对话记录出错", exc_info=True)

    def _now(self) -> float:
        if self.store is None:
            return 0.0
        try:
            return self.store.now()
        except Exception:  # noqa: BLE001
            return 0.0

    def _restore(self) -> None:
        """把这个角色最近几天聊的载回内存，当作接着聊的上下文。没有存盘就不载。"""
        if self.store is None:
            return
        try:
            messages = self.store.load(self.character, self.RESTORE_TURNS)
        except Exception:  # noqa: BLE001 - 读不出来就当没聊过
            log.debug("载回对话记录出错", exc_info=True)
            return
        while messages and messages[0]["role"] != "user":
            messages.pop(0)  # 开头多出来的它的回答：对应的那句提问已经不在了
        while messages and messages[-1]["role"] == "user":
            messages.pop()  # 末尾悬空的提问：它还没答
        self.history = messages
        self._file_seen = bool(messages)  # 载回来的话刚才还在文件里

    def _drop_if_cleared_elsewhere(self) -> None:
        """对话记录被别处清掉了（隐私中心的一键清空、主人手动删的文件）：内存里的也别再留着，
        不然下一句还会把「已经清空」的话带给模型。只在上次看到文件还在之后才这么判断。"""
        if self.store is None or not self.history or not self._file_seen:
            return
        try:
            os.stat(str(self.store.path))
            return  # 文件还在
        except FileNotFoundError:
            self.history = []
            self._file_seen = False
        except (AttributeError, OSError, TypeError, ValueError):
            pass  # 拿不准（没权限看、路径不像话）：不动，下次再查

    def _on_reply(self, say: str, action: str) -> None:
        self.busy = False
        pending, self._pending = self._pending, None
        if pending is not None:  # 答完之前被清空了：这一轮不记
            self._record(pending, say, action)
        if len(self.history) > self.MAX_HISTORY:
            self.history = self.history[-self.MAX_HISTORY :]
        if self.on_reply:
            self.on_reply(say, action)

    def _record(self, pending: Tuple[str, str, float], say: str, action: str) -> None:
        """一轮答完了：记进内存；有存盘的话，主人的话和它的回答一起写进文件。"""
        character, text, at = pending
        if self.store is not None:
            try:
                asked = self.store.append(character, "user", text, at=at)
                answered = self.store.append(character, "assistant", say, action=action)
                self._file_seen = bool(asked) and bool(answered)
            except Exception:  # noqa: BLE001 - 存不下来只记日志，对话照常
                log.debug("对话记录没存下来", exc_info=True)
        if self.store is None or character == self.character:
            self.history.append(
                {
                    "role": "assistant",
                    "content": json.dumps({"say": say, "action": action}, ensure_ascii=False),
                }
            )

    def _on_fail(self, message: str) -> None:
        self.busy = False
        self._pending = None
        if self.on_fail:
            self.on_fail(message)

    def shutdown(self, timeout_ms: int = 1500) -> None:
        """退出前等后台线程收尾，避免 QThread 还在跑就被销毁。"""
        worker, self._worker = self._worker, None
        if worker is not None and worker.isRunning():
            worker.wait(timeout_ms)
