"""天气伴侣：问一句外面的天气，下雨撑伞、高温扇扇子、下雪呵气、降温说一声。

真正的网络在插件线程里（一小时一问）；这里把「问什么、怎么读答案、什么时候有反应」
拆开测——网络那一步替掉，不联网。城市名是唯一出门的东西，请求里除了它和 format
参数不能带别的；读不出答案时安静，别的一概不受影响。
"""

import random
import urllib.request

from deskling.plugins.base import (
    ACTIVE,
    PERM_NETWORK,
    SETUP,
    TEXT,
    UNAVAILABLE,
    problems_of,
)
from deskling.plugins.weather import (
    DROP_CELSIUS,
    HOT_CELSIUS,
    Weather,
    WeatherReadError,
    accessories_for,
    build_request,
    classify,
    parse_reply,
    weather_url,
)


class FakeBridge:
    """把递进来的都记下来，不进宿主。"""

    def __init__(self) -> None:
        self.facts = {}
        self.moments = []

    def fact(self, plugin_id, name, value, ttl=None):
        self.facts[name] = value

    def moment(self, plugin_id, kind, data=None):
        self.moments.append((kind, dict(data or {})))


def _j1(code, temp):
    """wttr.in 的 format=j1 里现在天气那一节，别的都不用。"""
    return {
        "current_condition": [
            {"weatherCode": str(code), "temp_C": str(temp)},
        ]
    }


def _weather(city="北京", reply=None, error=None):
    """造一条集成，把「上网问」的那一步替掉。"""
    bridge = FakeBridge()
    integration = Weather(bridge=bridge, values=Weather.current_values({"city": city}))
    seen = []

    def fake_fetch(request, timeout=None):
        seen.append(request)
        if error is not None:
            raise WeatherReadError("网不通了")
        return reply

    integration._fetch = fake_fetch
    integration._seen = seen
    return integration, bridge


# ---------------------------------------------------------------- 声明
def test_the_declaration_is_modest():
    settings = {s.key for s in Weather.settings}
    kinds = {s.key: s.kind for s in Weather.settings}
    assert problems_of(Weather) == ()
    assert Weather.permissions == (PERM_NETWORK,)
    assert Weather.watches == ()
    assert "city" in settings
    assert kinds["city"] == TEXT
    assert Weather.poll_interval == 3600.0  # 一小时一问，天气变得没那么快


# ---------------------------------------------------------------- 请求只带城市名
def test_the_url_carries_the_city_and_nothing_else():
    assert weather_url("北京") == "https://wttr.in/%E5%8C%97%E4%BA%AC?format=j1"
    assert weather_url("New York") == "https://wttr.in/New%20York?format=j1"
    assert weather_url("shanghai") == "https://wttr.in/shanghai?format=j1"


def test_the_request_has_no_surprises():
    request = build_request("北京", "deskling/0.0.0")
    assert isinstance(request, urllib.request.Request)
    assert request.full_url == weather_url("北京")
    agent = request.get_header("User-agent")
    assert agent == "deskling/0.0.0"
    accept = request.get_header("Accept") or ""
    assert "json" in accept
    # 出门的东西只有这些：城市名在 URL 里，头里没有别的夹带
    assert request.get_header("Cookie") is None


# ---------------------------------------------------------------- 读答案
def test_wttr_conditions_are_sorted():
    assert classify(113) == "clear"  # 晴
    assert classify(116) == "cloud"  # 多云
    assert classify(143) == "cloud"  # 雾也当阴天
    assert classify(176) == "rain"  # 小雨
    assert classify(200) == "rain"  # 雷阵雨
    assert classify(179) == "snow"  # 小雪
    assert classify(335) == "snow"  # 大雪
    assert classify(999) == "cloud"  # 不认识的码：按阴天处理，不瞎反应


def test_the_reply_is_read_into_a_pair():
    assert parse_reply(_j1(113, 23)) == ("clear", 23)
    assert parse_reply(_j1(179, -5)) == ("snow", -5)  # 负温照读
    assert parse_reply({}) is None  # 没有这一节
    assert parse_reply({"current_condition": []}) is None  # 空的一节
    assert parse_reply({"current_condition": [{"weatherCode": "113"}]}) is None  # 没温度
    assert parse_reply({"current_condition": [{"temp_C": "23"}]}) is None  # 没天气码
    assert parse_reply({"current_condition": [{"weatherCode": "113", "temp_C": "暖"}]}) is None
    assert parse_reply("不是字典") is None


# ---------------------------------------------------------------- 天气配饰
def test_rain_brings_the_umbrella():
    assert accessories_for("rain", 20) == ("umbrella",)


def test_heat_brings_the_fan():
    assert accessories_for("clear", HOT_CELSIUS) == ("fan",)
    assert accessories_for("clear", HOT_CELSIUS - 1) == ()  # 差一度不算热


def test_rain_and_heat_can_hold_hands():
    worn = set(accessories_for("rain", HOT_CELSIUS))
    assert worn == {"umbrella", "fan"}


def test_fine_weather_carries_nothing():
    assert accessories_for("clear", 20) == ()
    assert accessories_for("cloud", 20) == ()
    assert accessories_for(None, None) == ()  # 没问到天气：什么都不戴


# ---------------------------------------------------------------- 一问一答的拍子
def test_no_city_means_setup_and_no_request():
    integration, bridge = _weather(city=" ")
    integration.poll(1000.0)
    assert integration.status.level == SETUP
    assert integration._seen == []  # 没出门
    assert bridge.facts == {}


def test_the_first_answer_arrives_quietly():
    integration, bridge = _weather(reply=_j1(176, 23))
    integration.poll(1000.0)
    assert integration.status.level == ACTIVE
    assert bridge.facts["condition"] == "rain"
    assert bridge.facts["temp"] == 23
    assert bridge.moments == []  # 第一次见面的温度不算「降」温，不打扰


def test_a_big_drop_gets_a_word():
    integration, bridge = _weather(reply=_j1(176, 23))
    integration.poll(1000.0)
    integration._fetch = lambda request, timeout=None: _j1(176, 23 - DROP_CELSIUS)
    integration.poll(4000.0)
    assert [kind for kind, _ in bridge.moments] == ["temperature_drop"]
    assert bridge.moments[0][1]["from"] == 23
    assert bridge.moments[0][1]["to"] == 23 - DROP_CELSIUS


def test_a_small_drop_stays_quiet():
    integration, bridge = _weather(reply=_j1(176, 23))
    integration.poll(1000.0)
    integration._fetch = lambda request, timeout=None: _j1(176, 21)
    integration.poll(4000.0)
    assert bridge.moments == []


def test_warming_updates_the_baseline_without_a_word():
    integration, bridge = _weather(reply=_j1(176, 17))
    integration.poll(1000.0)
    integration._fetch = lambda request, timeout=None: _j1(176, 23)  # 升温：不说话
    integration.poll(4000.0)
    assert bridge.moments == []
    integration._fetch = lambda request, timeout=None: _j1(176, 18)  # 但从新高往下五度就算
    integration.poll(8000.0)
    assert [kind for kind, _ in bridge.moments] == ["temperature_drop"]
    assert bridge.moments[0][1]["from"] == 23


def test_a_failed_question_is_honest_and_quiet():
    integration, bridge = _weather(reply=_j1(176, 23))
    integration.poll(1000.0)
    assert integration.status.level == ACTIVE
    integration._fetch = lambda request, timeout=None: (_ for _ in ()).throw(
        WeatherReadError("网断了")
    )
    integration.poll(4000.0)
    assert integration.status.level == UNAVAILABLE
    assert bridge.moments == []  # 问不成就不说，也不猜


def test_a_broken_reply_counts_as_unavailable():
    integration, bridge = _weather(reply={"current_condition": "坏了"})
    integration.poll(1000.0)
    assert integration.status.level == UNAVAILABLE


# ---------------------------------------------------------------- 画面这边
def test_the_weather_accessories_are_registered_and_private():
    from deskling.characters import accessories as wardrobe_registry

    umbrella = wardrobe_registry.find("umbrella")
    fan = wardrobe_registry.find("fan")
    assert umbrella is not None and fan is not None
    assert umbrella.festival_only and fan.festival_only  # 天气自己给的，衣柜里挑不到
    wardrobe_ids = {item.id for item in wardrobe_registry.wardrobe()}
    assert "umbrella" not in wardrobe_ids and "fan" not in wardrobe_ids


def test_snow_gives_breaths_and_clear_air_does_not():
    from conftest import Clock

    from deskling.behavior.signals import WorldSignals
    from deskling.behavior.sim import Bounds, PetSim

    SCREEN = Bounds(0, 1920, 1080)

    def _steps(sim, n=60):
        now = 1000.0
        for _i in range(n):
            now += 0.1
            sim.step(now, SCREEN)

    world = WorldSignals()
    world.set("weather.condition", "snow", source="weather", now=1000.0)
    snowy = PetSim("cat", "f", True, clock=Clock(), rng=random.Random(3), world=world)
    snowy.set_state("idle", duration=3600, now=1000.0)
    _steps(snowy)
    assert snowy.breaths  # 下雪天说话冒白汽

    plain = PetSim("cat", "f", True, clock=Clock(), rng=random.Random(3))
    plain.set_state("idle", duration=3600, now=1000.0)
    _steps(plain)
    assert plain.breaths == []  # 没问到天气：跟从前一模一样


def test_a_cold_snap_gets_a_word_when_there_is_room():
    from conftest import Clock, Recorder

    from deskling.behavior.lines import shared_lines
    from deskling.behavior.sim import PetSim

    clock = Clock()
    sink = Recorder()
    sim = PetSim("cat", "f", True, clock=clock, sink=sink, rng=random.Random(3))
    sim.set_state("idle", duration=3600, now=clock())
    sim.on_temperature_drop()
    assert len(sink.said) == 1
    assert sink.said[0] in shared_lines("zh").weather  # 说的是「添衣裳」那几句


def test_a_cold_snap_is_not_spoken_when_it_is_busy():
    from conftest import Clock, Recorder

    from deskling.behavior.sim import PetSim

    clock = Clock()
    sink = Recorder()
    sim = PetSim("cat", "f", True, clock=clock, sink=sink, rng=random.Random(3))
    sim.set_state("sleep", kind="manual", now=clock(), announce=False)
    sim.on_temperature_drop()
    assert sink.said == []  # 睡着了：不出声


def test_weather_lines_exist_in_both_languages():
    from deskling.behavior.lines import shared_lines

    assert shared_lines("zh").weather
    assert shared_lines("en").weather


def test_the_facts_fade_away_on_their_own():
    """事实只作数两个小时：服务挂了也不用谁去擦，画面自己就回到平常的样子。"""
    from deskling.behavior.signals import WorldSignals

    world = WorldSignals()
    world.set("weather.condition", "rain", source="weather", now=1000.0, ttl=7200.0)
    world.set("weather.temp", 23, source="weather", now=1000.0, ttl=7200.0)
    assert world.get("weather.condition", now=2000.0) == "rain"
    assert world.get("weather.temp", now=2000.0) == 23
    assert world.get("weather.condition", now=1000.0 + 7200.1) is None
    assert accessories_for(world.get("weather.condition", now=1000.0 + 7200.1), None) == ()
