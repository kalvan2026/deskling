"""隐私中心里删了什么，它脑子里那一份也要跟着没了——不然下一次存盘又写回去。
日志文件被占着的时候删不掉：删之前要先把句柄放开。"""

import logging
import logging.handlers
import random
import time

from deskling.behavior.bond import BondTracker
from deskling.behavior.collection import ITEMS
from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.mood import MoodTracker
from deskling.behavior.personality import AXES
from deskling.behavior.respond import KIND_AUTO
from deskling.behavior.sim import PetSim
from deskling.behavior.stats import CompanionStats
from deskling.behavior.story import StoryPlayer, load_stories
from deskling.core import logging_setup
from deskling.core.config import config_from_dict

NOW = time.mktime((2027, 3, 3, 10, 0, 0, 0, 0, -1))
MIND = (
    "bond",
    "mood",
    "stats",
    "story",
    "respond",
    "memory",
    "festivals",
    "personality",
    "collection",
)
LINE = "今天的风有点大"


def make(**kw) -> PetSim:
    base = {
        "rng": random.Random(7),
        "clock": lambda: NOW,
        "config": config_from_dict(
            {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}, env={}
        ),
        "festivals": FestivalEngine(enabled=True),
        "story": StoryPlayer(load_stories(lang="zh")),
        "personality": {"day": "2027-03-02", AXES[0]: 0.3},
        "collection": {"items": {ITEMS[0].id: "2027-03-01T10:00:00"}},
    }
    base.update(kw)
    return PetSim("cat", "f", **base)


def full(sim: PetSim) -> PetSim:
    """让它每一样都记着点东西。"""
    assert sim.pat(80, 100, NOW)
    sim.remember("我叫小王")
    sim.policy.note_spoken(LINE, KIND_AUTO, NOW)  # 今天说过的话
    sim.festivals.load_dict({"spring_goods": ["couplet"], "rewards": ["lantern"]})
    return sim


def test_deleting_a_category_clears_what_it_remembers_of_it():
    sim = full(make())
    assert sim.bond.points > 0 and sim.memory.items and sim.festivals.spring_goods
    assert sim.policy.to_dict()["seen_lines"] == [LINE]
    sim.forget_data(MIND)
    assert sim.bond.to_dict() == BondTracker().to_dict() and sim._bond_level == sim.bond.level
    assert sim.mood.to_dict(NOW) == MoodTracker().to_dict(NOW)
    assert sim.stats.to_dict() == CompanionStats().to_dict()
    assert sim.policy.to_dict() == {"seen_day": "", "seen_lines": []}
    assert not sim.memory.items and not sim.memory_prompt()
    assert sim.festivals.to_dict() == FestivalEngine(enabled=True).to_dict()
    assert sim.personality.to_dict() == {} and not sim.personality.traits()
    assert sim.collection.to_dict() == {} and sim.collection.count == 0
    assert not sim.story.has_progress()
    assert sim.progress_dirty, "内存里清了，盘上那一份也要跟着改"


def test_deleting_stories_stops_the_one_playing():
    sim = make()
    beat = sim.story_due("rest", NOW)
    assert beat is not None
    sim.start_scene(beat, NOW)
    assert sim.in_scene
    sim.forget_data(["story"])
    assert not sim.in_scene and not sim.story.has_progress()
    assert sim.collection.count == 1 and sim.personality.traits(), "别的不受影响"


def test_only_the_named_categories_go():
    sim = full(make())
    points, goods, trinkets = (
        sim.bond.points,
        list(sim.festivals.spring_goods),
        sim.collection.count,
    )
    sim.forget_data(["memory"])
    assert not sim.memory.items
    assert sim.bond.points == points and sim.festivals.spring_goods == goods
    sim.forget_data(["chat", "logs", "cache", "config", "nonsense", ""])  # 不归它管的
    assert sim.bond.points == points and sim.festivals.spring_goods == goods
    assert sim.collection.count == trinkets and sim.policy.to_dict()["seen_lines"] == [LINE]


def test_log_file_handles_are_let_go_before_deleting(tmp_path):
    """和 setup_logging 装的是同一种句柄：滚动写文件的那一种。"""
    logger = logging.getLogger("deskling.release_test")
    files = [tmp_path / "a.log", tmp_path / "b.log"]
    handlers = [
        logging.handlers.RotatingFileHandler(str(path), maxBytes=1024, backupCount=2)
        for path in files
    ]
    console = logging.NullHandler()
    for handler in handlers + [console]:
        logger.addHandler(handler)
    try:
        assert logging_setup.release_log_files(logger) == len(files)
        assert list(logger.handlers) == [console], "不写文件的那一个留着"
        assert all(h.stream is None for h in handlers), "文件句柄关掉了"
        for path in files:
            path.unlink()  # Windows 上句柄还占着的时候这一步会失败
        logger.info("再来一行")
        assert not any(path.exists() for path in files), "刚删掉就又建一个新文件，像是没删成"
        assert logging_setup.release_log_files(logger) == 0
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
