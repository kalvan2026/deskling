"""天气伴侣：问一句外面的天气，下雨撑伞、高温扇扇子、下雪呵气、降温说一声。

你填一个城市（就一个城市名），它隔一小时向 ``wttr.in`` 问一次「现在什么天气」。
出门的东西只有这个城市名和 ``format=j1`` 这一个参数，请求头里只有一行
``User-Agent`` 和一句「要 JSON」；不定位、不带别的。答案只在内存里放两个小时：
服务挂了也不用谁去擦，事实到了点自己散，画面自己回到平常的样子。

它对天气的反应分寸都在别人手里：下雨撑伞、高温扇扇子是配饰那边（``characters/``）
照事实戴的；降了 5 度说一声、下雪呵口气是行为那边（``behavior/``）按此刻的分寸定的。
这里只管问得着、读得出、报得准：问不成就安静，不猜。
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any, Optional, Tuple

from deskling import USER_AGENT
from deskling.plugins.base import (
    ACTIVE,
    PERM_NETWORK,
    SETUP,
    TEXT,
    UNAVAILABLE,
    Integration,
    Setting,
)

ID = "weather"

POLL_SEC = 3600.0  # 一小时一问：天气变得没那么快
FACT_TTL = 7200.0  # 报上去的答案作数两个小时；它不出声了，画面自己回到平常
READ_SEC = 10.0  # 问一句的耐心
DROP_CELSIUS = 5  # 从上一次问到的温度降了这么多，才值得说一声
HOT_CELSIUS = 33  # 这么热才扇扇子：差一度不算

# wttr.in 的天气码（WWO 那一套）按类归拢。雨夹雪（sleet）、冰珠落地是湿的，跟雨一路：
# 撑伞。码读不懂的按阴天算：不瞎反应。
CLEAR_CODES = (113,)
RAIN_CODES = (
    176,
    182,
    185,
    200,
    263,
    266,
    281,
    284,
    293,
    296,
    299,
    302,
    305,
    308,
    311,
    314,
    317,
    320,
    350,
    353,
    356,
    359,
    361,
    362,
    374,
    376,
    377,
    386,
    389,
)
SNOW_CODES = (
    179,
    227,
    230,
    323,
    326,
    329,
    331,
    332,
    334,
    335,
    338,
    363,
    365,
    367,
    368,
    371,
    392,
    395,
)


class WeatherReadError(Exception):
    """问天气没问成：网不通、服务不应、答案不是话。"""


# ---------------------------------------------------------------- 问什么、怎么读
def weather_url(city: str) -> str:
    """问天气的地址：城市名照 URL 的规矩编码，参数只要一个格式。"""
    return f"https://wttr.in/{urllib.parse.quote(str(city or '').strip())}?format=j1"


def build_request(city: str, agent: str = USER_AGENT) -> urllib.request.Request:
    """一次问话：地址带着城市名，头里只有「我是谁」和「请给 JSON」。"""
    request = urllib.request.Request(weather_url(city))
    request.add_header("User-Agent", agent)
    request.add_header("Accept", "application/json")
    return request


def classify(code: Any) -> str:
    """wttr.in 的天气码 → ``clear`` / ``cloud`` / ``rain`` / ``snow``。不认识的按阴天。"""
    text = str(code or "").strip()
    try:
        number = int(text)
    except ValueError:
        return "cloud"
    if number in CLEAR_CODES:
        return "clear"
    if number in RAIN_CODES:
        return "rain"
    if number in SNOW_CODES:
        return "snow"
    return "cloud"  # 多云、雾，和不认识的码


def parse_reply(reply: Any) -> Optional[Tuple[str, int]]:
    """wttr.in 的 ``j1`` 答案 → ``(天气类, 摄氏度)``。读不出的都算没问到，返回 None。"""
    if not isinstance(reply, dict):
        return None
    conditions = reply.get("current_condition")
    if not isinstance(conditions, list) or not conditions:
        return None
    now = conditions[0]
    if not isinstance(now, dict):
        return None
    code = str(now.get("weatherCode") or "").strip()
    if not code:
        return None
    try:
        celsius = int(str(now.get("temp_C") or "").strip())
    except ValueError:
        return None
    return classify(code), celsius


# ---------------------------------------------------------------- 天气配饰
def accessories_for(condition: Optional[str], temp: Optional[int]) -> Tuple[str, ...]:
    """这个天气该戴上什么：下雨撑伞、够热扇扇子，两个都占理就都拿着。"""
    held: list = []
    if condition == "rain":
        held.append("umbrella")
    hot = False
    if temp is not None:
        try:
            hot = int(temp) >= HOT_CELSIUS
        except (TypeError, ValueError):
            hot = False
    if hot:
        held.append("fan")
    return tuple(held)


# ---------------------------------------------------------------- 它自己
def fetch(request: urllib.request.Request, timeout: float = READ_SEC) -> Any:
    """真去问：打开请求、读答案、解成 JSON。出任何错都归成 ``WeatherReadError``。"""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return json.load(reply)
    except (OSError, ValueError) as err:  # 断网、超时、HTTP 错、答案不是 JSON
        raise WeatherReadError("问天气没问成") from err


class Weather(Integration):
    id = ID
    permissions = (PERM_NETWORK,)
    watches: Tuple[str, ...] = ()
    poll_interval = POLL_SEC
    settings = (Setting("city", kind=TEXT),)

    def __init__(self, bridge=None, values=None) -> None:
        super().__init__(bridge, values)
        self._baseline: Optional[int] = None  # 上一次问到的温度：从这儿往下数降了几度

    def start(self, now: float) -> None:
        self.poll(now)  # 第一拍现在就问：打开它的那一刻就知道外面什么天

    def poll(self, now: float) -> None:
        city = str(self.values.get("city") or "").strip()
        if not city:
            self.set_status(SETUP)  # 还没填城市：等着，不出门
            return
        try:
            reply = self._ask(city)
        except WeatherReadError:
            self.set_status(UNAVAILABLE)  # 问不成就不说，也不猜；隔一小时再看
            return
        parsed = parse_reply(reply)
        if parsed is None:
            self.set_status(UNAVAILABLE)  # 答案读不出来：如实说这会儿问不成
            return
        condition, temp = parsed
        self.set_status(ACTIVE)
        self.fact("condition", condition, ttl=FACT_TTL)
        self.fact("temp", temp, ttl=FACT_TTL)
        previous, self._baseline = self._baseline, temp
        if previous is not None and temp <= previous - DROP_CELSIUS:
            self.moment("temperature_drop", **{"from": previous, "to": temp})

    # ------------------------------------------------------------ 和服务谈话
    def _fetch(self, request: urllib.request.Request, timeout: float = READ_SEC) -> Any:
        """上网那一步单独一道门：测试把这一步替掉，就不联网。"""
        return fetch(request, timeout=timeout)

    def _ask(self, city: str) -> Any:
        return self._fetch(build_request(city, USER_AGENT))


INTEGRATION = Weather
