"""投喂：食物表是数据，每种角色爱吃的东西不一样；外加性格、投喂台词的完整性。"""

import json

import pytest

from deskling.behavior.foods import EMPTY_FOODS, TASTES, Food, FoodBook, food_book
from deskling.behavior.lines import shared_lines
from deskling.behavior.personality import TRAITS
from deskling.characters import registered
from deskling.characters.base import localized_lines

BUILT_IN = ("cat", "duck", "penguin")
TASTES_WITH_FULL = ("love", "ok", "no", "full")
# 「还行」的那一口按脾气说的话：傲娇的摇头，直率的吃得香
TASTE_TRAITS = ("tsundere", "direct")
FEED_KEYS = TASTES_WITH_FULL + TASTE_TRAITS


def _built_in_book():
    return FoodBook.load(None)


def test_every_character_has_its_own_menu_with_all_three_tastes():
    book = _built_in_book()
    for cid in BUILT_IN:
        foods = book.own_menu(cid)
        assert len(foods) >= 4, f"{cid} 至少四样"
        assert {food.like for food in foods} == set(TASTES), f"{cid} 爱吃、还行、不爱吃的都要有"
        assert len({food.id for food in foods}) == len(foods), "同一个角色下食物 id 不重复"
        for food in foods:
            assert food.emoji and food.zh and food.en, food
            assert len(food.zh) <= 6 and len(food.en) <= 20, "菜单项要短"
    assert book.shared_menu(), "没有自己 table 的角色吃大家都吃的"
    for food in book.shared_menu():
        assert food.like == "ok", "大家都吃的几样不难吃也不偏爱"
        assert food.emoji and food.zh and food.en


def test_menu_lists_the_own_table_and_falls_back_to_the_shared_one():
    book = FoodBook(
        {
            "cat": {
                "fish": Food("fish", "🐟", "小鱼干", "Dried fish", "love"),
                "lemon": Food("lemon", "🍋", "柠檬", "A lemon", "no"),
            },
            "_shared": {"apple": Food("apple", "🍎", "苹果", "An apple")},
        }
    )
    assert book.menu("cat") == [("fish", "小鱼干", "🐟"), ("lemon", "柠檬", "🍋")]
    assert book.menu("cat", "en") == [("fish", "Dried fish", "🐟"), ("lemon", "A lemon", "🍋")]
    assert book.menu("penguin") == [("apple", "苹果", "🍎")], "没有自己的表：列大家都吃的"
    assert book.menu("penguin", "en") == [("apple", "An apple", "🍎")]
    assert book.menu("fox") == [("apple", "苹果", "🍎")], "资源包带来的角色也一样"
    assert FoodBook().menu("cat") == [] and EMPTY_FOODS.menu("cat") == []
    assert Food("x").label() == "x" and Food("x").pocket() == ("🍽️", "x"), "什么都没写：用 id 和盘子"


def test_a_hand_built_book_drops_anything_that_is_not_food():
    book = FoodBook({"cat": {"fish": Food("fish"), "lemon": 1, "": Food("")}, "duck": 3})
    assert book.own_menu("cat") == (Food("fish"),)
    assert len(book) == 1 and book.menu("duck") == []


def test_find_looks_in_the_own_table_first_then_in_the_shared_one():
    book = FoodBook({"cat": {"fish": Food("fish", "🐟", "小鱼干", like="love")}})
    assert book.find("cat", "fish").like == "love"
    assert book.find("cat", "apple") is None
    assert book.find("cat", "") is None and book.find("cat", None) is None
    assert book.find("duck", "fish") is None, "别的角色的菜不乱吃"


def test_your_own_table_in_the_home_folder_overrides_food_by_food(tmp_path):
    table = {
        "_说明": "给人看的",
        "cat": {
            "fish": {"emoji": "🐟", "zh": "小鱼干", "en": "Dried fish", "like": "love"},
            "lemon": {"emoji": "🍋", "zh": "柠檬", "en": "A lemon", "like": "nope"},  # 不认识的口味
        },
        "not_a_table": 42,
        "_fox": {"rice": {"zh": "饭"}},
    }
    (tmp_path / "foods.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    merged = FoodBook.load(tmp_path)
    lemon = next(food for food in merged.own_menu("cat") if food.id == "lemon")
    assert lemon.like == "ok", "口味写错了当作还行"
    assert merged.find("cat", "treat") is not None, "没覆盖的还用内置的"
    assert merged.find("cat", "fish").like == "love"
    assert not merged.own_menu("not_a_table") and not merged.own_menu("_fox")
    assert len(merged) == len(_built_in_book()) + 0, "说明文字不算一节"
    (tmp_path / "foods.json").write_text("{写坏了", encoding="utf-8")
    assert FoodBook.load(tmp_path).find("cat", "dried_fish") is not None, "读不出来就只剩内置的"


def test_the_book_is_shared_and_a_broken_one_is_simply_empty(monkeypatch):
    monkeypatch.setattr("deskling.behavior.foods._book", None)
    first = food_book()
    assert food_book() is first and first.find("cat", "dried_fish") is not None

    def boom(home=None):
        raise RuntimeError("读不了")

    monkeypatch.setattr("deskling.behavior.foods._book", None)
    monkeypatch.setattr(FoodBook, "load", staticmethod(boom))
    assert food_book() is EMPTY_FOODS and EMPTY_FOODS.menu("cat") == []


# ---------------------------------------------------------------- 台词
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_shared_lines_cover_every_taste_and_the_moment_it_brings_something_back(lang):
    shared = shared_lines(lang)
    limit = 14 if lang == "zh" else 40
    for taste in FEED_KEYS:
        lines = shared.feed_lines(taste)
        assert len(lines) >= 2, f"{lang} 投喂「{taste}」至少两句"
        assert all(0 < len(line) <= limit for line in lines), lines
    assert len(shared.found) >= 2 and all(0 < len(line) <= limit for line in shared.found)
    for trait in TRAITS:
        lines = shared.personality_lines(trait)
        assert len(lines) >= 2 and all(0 < len(line) <= limit for line in lines), (trait, lines)


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_every_built_in_character_speaks_for_every_taste_and_trait(lang):
    limit = 14 if lang == "zh" else 40
    for character in registered():
        if character.id not in BUILT_IN:
            continue
        lines = localized_lines(character, lang)
        for taste in FEED_KEYS:
            assert len(lines.feed.get(taste, ())) >= 2, f"{character.id}/{lang} 投喂「{taste}」"
            assert all(0 < len(line) <= limit for line in lines.feed[taste])
        for trait in TRAITS:
            assert len(lines.personality.get(trait, ())) >= 2, (
                f"{character.id}/{lang} 性格「{trait}」"
            )
            assert all(0 < len(line) <= limit for line in lines.personality[trait])


def test_a_character_without_those_sections_simply_has_nothing_to_say():
    from deskling.characters.base import Lines

    empty = Lines(idle=("发呆",))
    assert empty.personality == {} and empty.feed == {}
