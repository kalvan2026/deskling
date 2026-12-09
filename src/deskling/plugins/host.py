"""集成的宿主：谁开着、谁出了事、它递来的东西怎么送到桌宠跟前。

宿主守三条：

- **你不开，它不起。** 配置 ``plugins.enabled`` 里列了的才起，默认一个都没有。
  列了不认识的名字（以后版本里拿掉的那个）就当没看见。
- **它出什么事，都只到它自己为止。** 每个开着的集成跑在自己的线程里：慢、卡住、
  抛异常，界面这一拍都不等它。抛了异常的这一次运行里不再起来；卡住太久
  （:data:`PluginHost.HANG_SEC`）的也一样——线程留在那儿随进程一起走，状态记成出错了。
- **它递来的东西只在界面线程上落地。** 事实、时刻都先放进一个信箱，窗口每一拍
  调一次 :meth:`PluginHost.pump`，在那里才写进 ``WorldSignals``、发上事件总线。
  桌宠那边（``behavior/``、``ui/``）因此永远不用管线程。

权限没给的时候：集成在 ``start`` 或 ``poll`` 里把状态设成 ``denied`` 就收工，宿主
不再来问，它放过的事实全收走——桌宠和没有这个功能时一模一样，只在设置窗口里留一行字。
等你给了权限，重启程序（或者在设置里关了再开）它才重来，中间不会一遍遍来要。

**只装内置的。** 集成的名单写死在 ``builtin.py`` 里，不从主目录、不从配置里找；
这里没有任何一处会去加载外面的可执行代码。
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple, Type

from deskling.behavior.signals import WorldSignals
from deskling.core.events import Event, EventBus
from deskling.plugins.base import (
    ACTIVE,
    FAILED,
    OFF,
    SETTLED,
    STARTING,
    UNAVAILABLE,
    Integration,
    Status,
    problems_of,
    same_values,
)
from deskling.plugins.builtin import builtin

log = logging.getLogger(__name__)

_KIND = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_TEXT_MAX = 200  # 事件里一项文字最长这么多
_TAKEN = ("event_type", "at")  # 总线自己的两个参数名，事件数据不能占用


class Answer(NamedTuple):
    """问一句集成，它答上来的。"""

    plugin_id: str
    text: str


class _Unit:
    """一条集成「这一次起来」的样子。每重起一次换一个新的，旧的那个线程收工后自然散掉。"""

    __slots__ = (
        "plugin_id",
        "integration",
        "thread",
        "events",
        "alive",
        "busy_since",
        "polls",
        "warned",
    )

    def __init__(self, plugin_id: str) -> None:
        self.plugin_id = plugin_id
        self.integration: Integration
        self.thread: Optional[threading.Thread] = None
        self.events: queue.Queue = queue.Queue()
        self.alive = True  # 线程还该不该接着跑
        self.busy_since: Optional[float] = None  # 这一回 poll / on_event 是几点进去的
        self.polls = 0  # 看过外面几回（诊断用）
        self.warned = False  # 它递来的东西不合规，说过一次就不再说


class _Broken(Integration):
    """连构造都没构造出来的那一个：替它在名单上占个位，状态是出错了。
    它从不登记、从不起线程，所以那个 id 只是用来过声明那一关的。"""

    id = "unbuilt"

    def __init__(self, status: Status) -> None:  # noqa: D107 - 不走基类的构造
        self.status = status
        self._bridge = None

    def start(self, now: float) -> None:
        return None

    def poll(self, now: float) -> None:
        return None


class _Wire:
    """宿主递给集成的那一小截线头（base.Bridge 的那一个）。"""

    __slots__ = ("_host", "_unit")

    def __init__(self, host: PluginHost, unit: _Unit) -> None:
        self._host = host
        self._unit = unit

    def fact(self, plugin_id: str, name: str, value: Any, ttl: Optional[float]) -> None:
        self._host._post("fact", self._unit, (name, value, ttl))

    def clear_fact(self, plugin_id: str, name: str) -> None:
        self._host._post("clear", self._unit, name)

    def moment(self, plugin_id: str, kind: str, data: Mapping[str, Any]) -> None:
        self._host._post("moment", self._unit, (kind, dict(data)))


class PluginHost:
    """把集成接上桌宠。界面线程用；集成的代码在各自的线程里。"""

    HANG_SEC = 600.0  # 一回 poll（或 start、on_event）超过这么久没回来，算卡住了
    RETRY_SEC = 300.0  # 「这会儿做不了」的集成，隔这么久再试一回
    MIN_POLL_SEC = 1.0  # 看外面的间隔再短也不短过这个
    STOP_WAIT_SEC = 2.0  # 退出时最多等各条线程这么久，超了就走（它们是守护线程）
    MAX_PER_PUMP = 64  # 一拍最多从信箱里拿这么多条，免得一个话多的拖慢画面
    MAX_INBOX = 512  # 信箱里攒了这么多就不再往里放（桌宠停着的那阵子不算数）
    STALE_SEC = 30.0  # 一个时刻递来超过这么久才落地，就当它已经过去了
    MAX_EVENTS = 64  # 排着等某条集成处理的桌宠事件最多这么多，多了丢新的
    MOMENT_KEYS = 8  # 一个时刻最多带这么多项

    def __init__(
        self,
        integrations: Optional[Sequence[Type[Integration]]] = None,
        *,
        bus: Optional[EventBus] = None,
        world: Optional[WorldSignals] = None,
        enabled: Sequence[str] = (),
        settings: Optional[Mapping[str, Any]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._known: Dict[str, Type[Integration]] = {}
        for cls in builtin() if integrations is None else integrations:
            self._declare(cls)
        self._bus = bus
        self.world: WorldSignals = world if isinstance(world, WorldSignals) else WorldSignals()
        self._enabled: Tuple[str, ...] = self._normalize(enabled)
        self._settings: Dict[str, Dict[str, Any]] = self._clean(settings)
        self._given: Dict[str, Dict[str, Any]] = {}  # 每条集成起的时候拿的是哪一份
        self._clock = clock
        self._inbox: queue.Queue = queue.Queue()
        self._units: Dict[str, _Unit] = {}
        self._listening = False
        self._unsubscribe: Optional[Callable[[], None]] = None

    # ---------------------------------------------------------------- 名单

    def _declare(self, cls: Any) -> None:
        problems = problems_of(cls)
        plugin_id = getattr(cls, "id", "")
        if problems:
            log.error(
                "集成 %s 登记不了，跳过：%s",
                plugin_id or getattr(cls, "__name__", "?"),
                "；".join(problems),
            )
            return
        if plugin_id in self._known:
            log.error("集成 %s 登记了两回，只认第一个", plugin_id)
            return
        self._known[plugin_id] = cls

    def _normalize(self, enabled: Sequence[str]) -> Tuple[str, ...]:
        wanted: List[str] = []
        for item in enabled if isinstance(enabled, (list, tuple)) else ():
            plugin_id = str(item).strip()
            if plugin_id in self._known and plugin_id not in wanted:
                wanted.append(plugin_id)
        return tuple(wanted)

    def _clean(self, raw: Any) -> Dict[str, Dict[str, Any]]:
        """各条集成的设置按它自己的声明洗一遍（没打开的也洗：设置窗口要现出现在的值）。"""
        given = raw if isinstance(raw, Mapping) else {}
        return {
            plugin_id: cls.current_values(given.get(plugin_id))
            for plugin_id, cls in self._known.items()
            if plugin_id in given
        }

    def values(self, plugin_id: str) -> Dict[str, Any]:
        """一条集成的设置现在是什么（洗过的；没答过的就是它声明的默认值）。"""
        cls = self._known.get(plugin_id)
        return cls.current_values(self._settings.get(plugin_id)) if cls is not None else {}

    @property
    def known(self) -> Tuple[Type[Integration], ...]:
        """登记得上的全部集成，按登记的先后。"""
        return tuple(self._known.values())

    @property
    def enabled(self) -> Tuple[str, ...]:
        return self._enabled

    def is_enabled(self, plugin_id: str) -> bool:
        return plugin_id in self._enabled

    def status(self, plugin_id: str) -> Status:
        """一条集成此刻的状态。开关关着的一律是 off，不管它上一回是怎么收工的。"""
        if plugin_id not in self._enabled or not self._listening:
            return Status(OFF)
        unit = self._units.get(plugin_id)
        return unit.integration.status if unit is not None else Status(STARTING)

    def running(self) -> Tuple[str, ...]:
        """线程还跑着的那些。"""
        return tuple(pid for pid in self._enabled if pid in self._units and self._units[pid].alive)

    # ---------------------------------------------------------------- 开和关

    def start(self) -> None:
        """起来：开始听桌宠的事件，把开关打开了的集成一条条起起来。"""
        if not self._listening:
            if self._bus is not None:
                self._unsubscribe = self._bus.subscribe_all(self._on_event)
            self._listening = True
        for plugin_id in self._enabled:
            self._launch(plugin_id)

    def apply(self, enabled: Sequence[str], settings: Optional[Mapping[str, Any]] = None) -> None:
        """开关或者设置变了：新打开的起起来，关掉的收工，你改了它问的东西的那条从头来一遍
        （它正等着你补的那一步，多半就是这个）。还没 start 过的只是记下。

        ``settings`` 不传就是「设置没动」。本来就开着、设置也没动、却已经收工了的
        （权限没给、出错了）不趁这时候重来：存了别的设置不算你补了它等的那一步。"""
        wanted = self._normalize(enabled)
        given = self._clean(settings) if settings is not None else self._settings
        for plugin_id in self._enabled:
            if plugin_id not in wanted:
                self._shutdown(plugin_id)
        fresh = [plugin_id for plugin_id in wanted if plugin_id not in self._enabled]
        changed = [
            plugin_id
            for plugin_id in wanted
            if plugin_id in self._enabled
            and not same_values(
                self._known[plugin_id].current_values(given.get(plugin_id)),
                self._given.get(plugin_id),
            )
        ]
        self._enabled = wanted
        self._settings = given
        if self._listening:
            for plugin_id in fresh:
                self._launch(plugin_id)
            for plugin_id in changed:
                self.restart(plugin_id)

    def restart(self, plugin_id: str) -> None:
        """让它从头来一遍：你补了它等的那一步（选了文件夹、给了权限）之后调。"""
        if plugin_id not in self._enabled:
            return
        self._shutdown(plugin_id)
        if self._listening:
            self._launch(plugin_id)

    def stop(self) -> None:
        """收工（退出程序的时候）。最多等 STOP_WAIT_SEC，不等那些卡着的。"""
        self._drop_listener()
        units = [self._shutdown(plugin_id) for plugin_id in list(self._units)]
        deadline = time.monotonic() + self.STOP_WAIT_SEC
        for unit in units:
            thread = unit.thread
            if thread is not None and thread.is_alive():
                thread.join(max(0.0, deadline - time.monotonic()))

    def _drop_listener(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self._listening = False

    def _launch(self, plugin_id: str) -> Optional[_Unit]:
        if plugin_id in self._units and self._units[plugin_id].alive:
            return None
        unit = _Unit(plugin_id)
        self._units[plugin_id] = unit
        cls = self._known[plugin_id]
        try:
            values = cls.current_values(self._settings.get(plugin_id))
            unit.integration = cls(bridge=_Wire(self, unit), values=values)
            self._given[plugin_id] = values
        except Exception:  # noqa: BLE001 - 集成的问题到此为止
            log.exception("集成 %s 起不来，这一次运行里不再起来", plugin_id)
            unit.integration = _Broken(Status(FAILED, "plug_note_failed"))
            unit.alive = False
            return unit
        unit.integration.status = Status(STARTING)
        unit.thread = threading.Thread(
            target=self._run,
            args=(unit,),
            name=f"deskling-plugin-{plugin_id}",
            daemon=True,
        )
        try:
            unit.thread.start()
        except RuntimeError:  # 起不了新线程（系统里线程用满了）
            log.exception("集成 %s 的线程起不来", plugin_id)
            unit.integration.status = Status(FAILED, "plug_note_failed")
            unit.thread = None
            unit.alive = False
        return unit

    def _shutdown(self, plugin_id: str) -> Optional[_Unit]:
        """让它收工：不再算活着，把它放过的事实立刻收走，再把在等的线程叫醒。"""
        unit = self._units.pop(plugin_id, None)
        self.world.drop(plugin_id)
        if unit is None:
            return None
        unit.alive = False
        unit.events.put(None)
        return unit

    # ---------------------------------------------------------------- 集成的线程

    def _run(self, unit: _Unit) -> None:
        it = unit.integration
        try:
            if self._call(unit, "start", it.start, self._clock()):
                return
            if self._settled(unit):
                return
            while unit.alive:
                try:
                    item = unit.events.get(timeout=self._interval(unit))
                except queue.Empty:
                    item = None
                if not unit.alive:
                    break
                if item is None:
                    unit.polls += 1
                    if self._call(unit, "poll", it.poll, self._clock()):
                        break
                elif self._call(unit, "on_event", it.on_event, item):
                    break
                if self._settled(unit):
                    break  # 权限没了、要你先做一步：安静待着，不再来问
        finally:
            unit.alive = False
            unit.busy_since = None
            if it.status.quiet:  # 等你先做一步、权限没给、这会儿连不上
                log.info("集成 %s 安静下来了：%s", unit.plugin_id, it.status.level)
            try:
                it.stop()
            except Exception:  # noqa: BLE001 - 收工时出错也只是它自己的事
                log.exception("集成 %s 收工时出错", unit.plugin_id)

    def _settled(self, unit: _Unit) -> bool:
        """它做了一回事之后问一句：收工了没有。

        不在好好跑着的（也还没落到「这会儿做不了」），它放过的事实就都收走——
        桌宠和没有这个功能时一模一样。到了该收工的状态就回 True，线程到此为止。
        """
        level = unit.integration.status.level
        if level not in (STARTING, ACTIVE, UNAVAILABLE):
            self._post("drop", unit, None, force=True)
        return level in SETTLED

    def _call(self, unit: _Unit, where: str, fn: Callable, *args: Any) -> bool:
        """调集成的一样东西。出了错记下来、把它记成出错了，返回 True。"""
        unit.busy_since = self._clock()
        try:
            fn(*args)
        except Exception:  # noqa: BLE001 - 集成的问题到此为止
            log.exception("集成 %s 在 %s 里出错了，这一次运行里不再起来", unit.plugin_id, where)
            self._fail(unit, "failed")
            return True
        finally:
            unit.busy_since = None
        return False

    def _interval(self, unit: _Unit) -> float:
        try:
            seconds = float(unit.integration.poll_interval)
        except (TypeError, ValueError):
            seconds = 60.0
        if not seconds >= self.MIN_POLL_SEC:  # 负数、零、不是数，都按下限来
            seconds = self.MIN_POLL_SEC
        if unit.integration.status.level == UNAVAILABLE:
            seconds = max(seconds, self.RETRY_SEC)
        return seconds

    def _fail(self, unit: _Unit, note: str) -> None:
        """把它记成出错了：线程别再跑，它放过的事实收走，设置窗口里留一行字。"""
        unit.alive = False
        unit.integration.status = Status(FAILED, "plug_note_" + note)
        self._post("drop", unit, None, force=True)

    # ---------------------------------------------------------------- 递进来的东西

    def _post(self, kind: str, unit: _Unit, payload: Any, force: bool = False) -> None:
        if force or self._inbox.qsize() < self.MAX_INBOX:
            self._inbox.put((kind, unit, payload, self._clock()))

    def pump(self, now: Optional[float] = None) -> Tuple[str, ...]:
        """每一拍调一次（界面线程）：把集成递来的事实落地、时刻发上总线，收走过期的。
        返回这一拍发上总线的事件名。"""
        at = self._clock() if now is None else now
        self._check_hangs(at)
        emitted: List[str] = []
        for _ in range(self.MAX_PER_PUMP):
            try:
                kind, unit, payload, posted = self._inbox.get_nowait()
            except queue.Empty:
                break
            if self._units.get(unit.plugin_id) is not unit:
                continue  # 重起过了：这是它上一辈子的事
            if kind == "drop":
                self.world.drop(unit.plugin_id)
                continue
            if not unit.alive:
                continue  # 停了、出错了：它说过的话不算数了
            name = unit.plugin_id
            # 在信箱里等了多久。没人看的那阵子（锁着屏）一拍都不走，攒下的东西这时才落地
            age = max(0.0, at - posted)
            if kind == "fact":
                fact_name, value, ttl = payload
                seconds = self._seconds(ttl)
                # 递来的时候还在期内才落；落下来之后还能作数多久，从递来那一刻算起
                if (ttl is None or age < seconds) and self._usable(unit, fact_name, "fact"):
                    self.world.set(f"{name}.{fact_name}", value, source=name, now=posted, ttl=ttl)
            elif kind == "clear":
                if self._usable(unit, payload, "clear"):
                    self.world.clear(f"{name}.{payload}", source=name)
            elif kind == "moment":
                if age > self.STALE_SEC:
                    continue  # 事情早过去了：这时候才说，就不是「此刻」了
                event_type = self._emit(unit, payload, posted)
                if event_type is not None:
                    emitted.append(event_type)
        self.world.prune(at)
        return tuple(emitted)

    @staticmethod
    def _seconds(ttl: Any) -> float:
        """期限是多少秒。写得不像数的、负的，都当 0（也就是已经过期）。"""
        try:
            return max(0.0, float(ttl))
        except (TypeError, ValueError):
            return 0.0

    def _usable(self, unit: _Unit, name: Any, what: str) -> bool:
        """事实的名字得像个名字。不像的说一回，东西不收。"""
        if isinstance(name, str) and name.strip():
            return True
        if not unit.warned:
            unit.warned = True
            log.warning("集成 %s 递来的 %s 没有名字，不收", unit.plugin_id, what)
        return False

    def _emit(
        self, unit: _Unit, payload: Tuple[str, Mapping[str, Any]], at: float
    ) -> Optional[str]:
        kind, data = payload
        if self._bus is None:
            return None
        clean: Dict[str, Any] = {}
        good = isinstance(kind, str) and _KIND.match(kind) is not None
        if good and isinstance(data, Mapping):
            for key, value in list(data.items())[: self.MOMENT_KEYS]:
                if not (isinstance(key, str) and _KEY.match(key) and key not in _TAKEN):
                    good = False
                    break
                if value is None or isinstance(value, (bool, int)):
                    clean[key] = value
                elif isinstance(value, float):
                    clean[key] = value if value == value else 0.0
                elif isinstance(value, str):
                    clean[key] = value[:_TEXT_MAX]
                else:
                    good = False  # 列表、对象：时刻只带文字和数字
                    break
        if not good:
            if not unit.warned:
                unit.warned = True
                log.warning(
                    "集成 %s 递来的时刻不合规，不收（名字用小写字母和下划线，只带文字和数字）",
                    unit.plugin_id,
                )
            return None
        event_type = f"plugin.{unit.plugin_id}.{kind}"
        if clean:
            self._bus.emit(event_type, at, **clean)
        else:
            self._bus.emit(event_type, at)
        return event_type

    def _check_hangs(self, now: float) -> None:
        for unit in list(self._units.values()):
            since = unit.busy_since
            if unit.alive and since is not None and now - since > self.HANG_SEC:
                log.error(
                    "集成 %s 卡住了：超过 %.0f 秒没回来，这一次运行里不再起来",
                    unit.plugin_id,
                    self.HANG_SEC,
                )
                self._fail(unit, "hung")

    def _units_now(self) -> List[_Unit]:
        """这一刻开着的清单。事件是哪个线程发的都有，抄名单的时候界面线程可能正在改它：
        抄不成就再抄一回。"""
        for _ in range(8):
            try:
                return list(self._units.values())
            except RuntimeError:
                continue
        return []

    def _on_event(self, event: Event) -> None:
        """桌宠的事件：只把 ``pet.*`` 转给列了要听的集成。主人的事（``owner.*``）不外传。"""
        if not event.type.startswith("pet."):
            return
        for unit in self._units_now():
            integration = getattr(unit, "integration", None)  # 刚登记、还没构造完的那一小会儿
            if (
                integration is not None
                and unit.alive
                and event.type in integration.watches
                and unit.events.qsize() < self.MAX_EVENTS
            ):
                unit.events.put(Event(event.type, event.at, dict(event.data)))

    # ---------------------------------------------------------------- 问一句

    def ask(self, question: str, now: Optional[float] = None) -> Optional[Answer]:
        """问开着的集成一句（「下一场会是几点」）。按登记的先后，谁先答上算谁的。"""
        at = self._clock() if now is None else now
        text_in = str(question or "")
        for plugin_id in self._enabled:
            unit = self._units.get(plugin_id)
            if unit is None or not unit.alive or unit.integration.status.level != ACTIVE:
                continue
            try:
                text = unit.integration.answer(text_in, at)
            except Exception:  # noqa: BLE001 - 答不上来就答不上来，桌宠不受影响
                log.exception("集成 %s 在 answer 里出错了，这一次运行里不再起来", plugin_id)
                self._fail(unit, "failed")
                continue
            if isinstance(text, str) and text.strip():
                return Answer(plugin_id, text.strip())
        return None

    # ---------------------------------------------------------------- 诊断

    def snapshot(self, now: Optional[float] = None) -> Dict[str, Any]:
        """此刻的样子：每条集成的状态、看过几回，和外面的事实。排查「它怎么不动」的时候看。"""
        at = self._clock() if now is None else now
        return {
            "plugins": {
                pid: {
                    "status": self.status(pid).level,
                    "polls": self._units[pid].polls if pid in self._units else 0,
                }
                for pid in self._known
            },
            "facts": self.world.snapshot(at),
        }


__all__ = ["Answer", "PluginHost"]
