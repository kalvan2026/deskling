"""examples/packs 里的两个官方台词包：装得上、结构对、每句话守规矩，README 照着做得通。

台词包只换它说的话：写了的栏目换成包里的，没写的还是角色原来的。这里一律用加载器
（packs.scan / packs.apply）把包原样拷进一个临时主目录来验，不联网、不开窗口。
"""

import json
import re
import shutil
from pathlib import Path

import pytest

from deskling import packs
from deskling.behavior.mood import MOODS
from deskling.behavior.personality import TRAITS
from deskling.behavior.story import GUILT_WORDS, MAX_LINE_EN_LEN, MAX_LINE_LEN
from deskling.characters import base
from deskling.render import sprites

ROOT = Path(__file__).resolve().parents[1]
PACKS_ROOT = ROOT / "examples" / "packs"
README = PACKS_ROOT / "README.md"

PACK_IDS = ("exam_prep", "parenting")  # 包 id 只写在这一处，和目录名保持一致
CHARACTERS = ("cat", "duck", "penguin")
GENERIC = base.LINES_OVERLAY_DEFAULT  # "_default"：垫底的通用版
LINE_FILES = CHARACTERS + (GENERIC,)
LANGS = ("zh", "en")

POOLS = ("idle", "land", "sleep", "wake", "owner_back", "come", "morph", "morph_variant", "bye")
GROUPS = {
    "timed": set(base.TIME_TAGS),
    "mood": set(MOODS),
    "personality": set(TRAITS),
    "feed": {"love", "ok", "no", "full", "tsundere", "direct"},
}


# ---------------------------------------------------------------- 内容上的规矩
MAX_LEN = {"zh": MAX_LINE_LEN, "en": MAX_LINE_EN_LEN}


def _words(text):
    """词表的一种省地方的写法：几段字符串拼起来就是一张表。中文的词之间空一格；
    英文的短语自己带空格，短语之间用竖线隔开。"""
    words = []
    for line in text.splitlines():
        parts = line.split("|") if "|" in line else line.split()
        words.extend(part.strip() for part in parts if part.strip())
    return tuple(words)


# 这些词一出现，多半是在催、在打气、在评价人、在替人拿主意、在预设用它的人是谁。
# 中文按子串查；英文按整个词查（见 broken_rule），所以 son 不会误伤 sun。
BANNED_WORDS = {
    "zh": _words(  # 催人往前赶、倒计时
        "加油 赶快 赶紧 快点 快一点 快去 抓紧 趁早 磨蹭 催 "
        "倒计时 还剩 剩下 来不及 来得及 再不 还不快 都几点 什么时候 怎么还没 怎么才 "
        "效率 进度 落后 偷懒 拖延 摸鱼 走神 分心 熬夜 手机 "
        # 打气、预测结果
        "你可以 你能行 你行的 相信你 你肯定 你一定 一定能 一定行 稳了 "
        "必过 包过 必胜 上岸 逆袭 冲刺 押题 坚持 撑住 "
        # 评价人做得怎么样
        "厉害 真棒 聪明 干得 得好 不错 努力 用功 认真 专心 真行 真乖 "
        "分数 排名 名次 考上 录取 考试 考前 "
        # 离不开主人、卖惨
        "离不开 离了我 没你不行 没你我 没有你我 没有我你 没我你 怎么办 "
        "等了好久 久等 还知道回来 好孤单 寂寞 求求 求你了 陪我玩 陪陪我 快回来 "
        # 替人做决定、给建议
        "应该 建议 不妨 记得 别忘了 早点 睡吧 去睡 喝点 喝口 吃点 吃吧 必须 "
        # 预设家庭结构
        "儿子 女儿 爸爸 妈妈 老公 老婆 父亲 母亲 宝爸 宝妈 奶爸 爷爷 奶奶 外公 外婆 二胎 "
        # 评价怎么带孩子、给育儿建议
        "育儿 早教 辅食 断奶 母乳 奶粉 奶瓶 把尿 哄睡 夜奶 喂饭 听话 发脾气 规矩 惯着 "
        "惯坏 宠坏 睡整觉 多陪 少让 亲子 启蒙 识字 认字 "
        # 品牌、别人作品里的形象
        "佩奇 汪汪 奥特曼 艾莎 米老鼠 米妮 唐老鸭 迪士尼 乐高 费雪 熊出没 光头强 哆啦 "
        "皮卡丘 凯蒂 芭比 樱桃小丸子 蜡笔小新 喜羊羊 灰太狼 海绵宝宝 派大星 天线宝宝 "
        "托马斯 超级飞侠 小猪 巧虎 宝可梦 面包超人"
    ),
    "en": _words(  # hurrying, counting down
        "hurry | quickly | faster | deadline | days left | too late | last minute | catch up | "
        "behind schedule | behind on | lazy | slack | phone | scroll | screen time | "
        # cheering, predicting results
        "come on | you got this | you can do | you can | you could | you will | you'll do | "
        "believe in you | trust yourself | proud of you | the best | good job | well done | "
        "nice work | great work | good luck | keep going | stay strong | hang in there | "
        "fail | give up | score | "
        # can't live without the owner
        "without you | need you | all alone | lonely | waiting for you | waited | can't live | "
        "stay with me | play with me | "
        # deciding for them, giving advice
        "should | must | have to | need to | ought to | why don't you | don't you | how about | "
        "why not | remember to | make sure | be sure | try to | go to bed | get some rest | "
        "take a break | drink water | cheer up | calm down | it'll be fine | you'll be fine | "
        "everything will | "
        # assuming who uses it
        "son | daughter | dad | mom | daddy | mummy | mommy | father | mother | husband | wife | "
        "grandma | grandpa | boy | girl | "
        # parenting advice
        "breastfeed | baby formula | discipline | potty"
    ),
}

# 词表兜不住的句式：「该…了」「别…了」是催，一串日期单位是具体的日期时间。
URGING_PATTERNS = {
    "zh": (
        r"该[^，。！？…~]{0,6}了",
        r"(?<![特区分识判差级告辞离别道个性送作惜阔])别[^，。！？…~]{0,4}了",
        r"别(玩|刷|偷懒|拖延|熬夜|分心|走神|摸鱼|偷看)",
        r"不要(玩|刷|偷懒|拖延|熬夜)",
        r"快(去|点|点去)",
    ),
    "en": (r"\bdon'?t\s+(you|play|stay|stop|go|worry|work|study|be|forget|mind)\b",),
}

CLOCK_PATTERNS = {
    "zh": (
        r"\d\s*(月|日|号|点|时|分|周|天|季|年)",
        r"(周|星期|礼拜)[一二三四五六日天0-9]",
        r"[一二三四五六七八九十]+月",
        r"(初|廿)[一二三四五六七八九十]",
        r"(?<!有)[二三四五六七八九十两]+点",
        r"[一二三四五六七八九十百两]+天(后|之前|以前|以后)",
        r"\d+[:：]\d+",
    ),
    "en": (
        r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
        r"\b(january|february|march|april|june|july|august|september|october|november"
        r"|december)\b",
        r"\b(january|february|march|april|may|june|july|august|september|october|november"
        r"|december)\s+\d",
        r"\d\s*(am|pm|o'clock)",
        r"\d+\s*(day|days|week|weeks|hour|hours|month|months)\b",
        r"\b\d{1,2}(st|nd|rd|th)\b",
    ),
}

# 词表要拦得住的反例：催人的话和投稿里最常见的那些变体
COUNTEREXAMPLES = {
    "zh": _words(
        "该复习了 | 别玩手机了 | 还剩几天了 | 来不及了 | 快点写 | 赶紧看书 | 加油哦你是最棒的 | "
        "你可以的 | 稳了 | 再不写就完了 | 怎么才来 | 我等了好久 | 你儿子真乖 | 多陪陪孩子 | "
        "你应该早点睡 | 记得喝水 | 小猪佩奇 | 离了我你可怎么办 | 别离开我 | 都怪我 | "
        "三点了 | 现在是3点 | 12月20日 | 周一见 | 十二月二十五日 | 晚上9:30 | 五天后 | 礼拜天"
    ),
    "en": _words(
        "You should keep going | Come on, you got this | Good luck! | Hurry up | Only 3 days left | "
        "Don't play on your phone | Your son is so cute | See you Monday | It's 10 pm | "
        "The exam is on May 5 | It's on the 5th | You must keep going | Proud of you! | Catch up! | "
        "2 weeks left | Don't leave me | I can't live without you | That's my fault"
    ),
}
# 词表不该误伤的话
HARMLESS = {
    "zh": _words(
        "光圈边上，我占了个角喵 | 零碎的觉也算觉，喵 | 手记：觉是分几段睡的 | 你忙你的 | 晚安 | "
        "这个角落特别安静"
    ),
    "en": _words(
        "You under the lamp. That's nice, meow | Not this one, thanks | "
        "Broken sleep still counts as sleep | You do you | Leaning on your shoulder"
    ),
}

# 三只角色的口癖。去掉它们剩下的才是「话本身」，用来看两句话是不是同一句。
TICKS = {
    "zh": ("嘎唧", "喵呜", "喵嗷", "喵", "嘎嘎", "嘎", "鸭鸭", "鸭"),
    "en": re.compile(r"squink|meow|quack|duck", re.IGNORECASE),
}

# 数量宁缺毋滥：(最少, 最多)
AMOUNTS = {"idle": (8, 12)}
GROUP_AMOUNTS = {"timed": (2, 4), "mood": (2, 3), "personality": (1, 2), "feed": (1, 2)}
# 换口吻的包，心情、脾气、投喂样样都要写到；时段不必都写
ALL_SUBS_REQUIRED = ("mood", "personality", "feed")
TIMED_SUBS_AT_LEAST = 4

# 一只别人用角色包做的角色：台词写在角色文件里，台词包里没有它的专属文件。
# 拿它验通用版：没有专属文件的角色，说的是通用版的闲逛。
A_TEMPLATE_FRIEND = {
    "name": "小团子",
    "names": {"en": "Dango"},
    "emoji": "🍡",
    "template": {
        "colors": {
            "out": [150, 122, 104],
            "body_top": [255, 255, 255],
            "body_bot": [246, 232, 214],
        },
        "eyes": {"dx": 9},
    },
    "variants": [{"id": "m", "name": "白团子"}],
    "lines": {
        "zh": {
            "greeting": "啾~ 小团子来啦",
            "idle": ["啾~", "软软的"],
            "land": ["啾！"],
            "sleep": ["Zzz…"],
            "wake": ["啾？"],
            "owner_back": ["你回来啦"],
        },
        "en": {
            "greeting": "Chu~ Dango is here",
            "idle": ["Chu~", "So soft"],
            "land": ["Chu!"],
            "sleep": ["Zzz…"],
            "wake": ["Chu?"],
            "owner_back": ["You're back"],
        },
    },
}
FRIEND_PACK = "little_friend"
FRIEND_ID = "dango"


def broken_rule(lang, text):
    """这句话坏了哪一条规矩：返回一句说明；守规矩返回 None。lang 是 zh 或 en。"""
    if not text.strip():
        return "是空白"
    if text != text.strip():
        return "首尾有多余的空白"
    if len(text) > MAX_LEN[lang]:
        return f"太长（{len(text)} 个字符，上限 {MAX_LEN[lang]}）"
    low = text.lower()
    if lang == "en":
        for word in BANNED_WORDS["en"]:
            if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", low):
                return f"带着不该有的词「{word}」"
    else:
        for word in BANNED_WORDS["zh"]:
            if word in low:
                return f"带着不该有的词「{word}」"
    for word in GUILT_WORDS:
        if word in low:
            return f"责怪或卖惨（「{word}」）"
    for pattern in URGING_PATTERNS[lang]:
        if re.search(pattern, low):
            return f"在催人（/{pattern}/）"
    for pattern in CLOCK_PATTERNS[lang]:
        if re.search(pattern, low):
            return f"写了日期时间（/{pattern}/）"
    mixed_in = r"[A-Za-z]{3,}" if lang == "zh" else r"[一-鿿]"
    if re.search(mixed_in, text):
        return "混进了另一种语言"
    return None


def _has_tick(lang, text):
    if lang == "zh":
        return any(tick in text for tick in TICKS["zh"])
    return bool(TICKS["en"].search(text))


def _bare(lang, text):
    """去掉口癖、标点和大小写，只剩话本身：用来看两句话是不是同一句。"""
    if lang == "zh":
        for tick in TICKS["zh"]:
            text = text.replace(tick, "")
    else:
        text = TICKS["en"].sub("", text)
    return re.sub(r"\W", "", text)


# ---------------------------------------------------------------- 读包
def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _pack_dir(pack_id):
    return PACKS_ROOT / pack_id


def _lines(pack_id, name):
    """包里一份台词文件：{语言: {栏目: 一句话 | 列表 | {小栏目: 列表}}}。"""
    return _read(_pack_dir(pack_id) / "lines" / f"{name}.json")


def _install(home, pack_id):
    """把包原样拷进一个临时主目录（绝不碰真实的主目录）。"""
    shutil.copytree(_pack_dir(pack_id), home / "packs" / pack_id)


def _install_friend(home):
    pack = home / "packs" / FRIEND_PACK
    (pack / "characters").mkdir(parents=True)
    manifest = {"schema_version": 1, "id": FRIEND_PACK, "name": A_TEMPLATE_FRIEND["name"]}
    (pack / "pack.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    friend = json.dumps(A_TEMPLATE_FRIEND, ensure_ascii=False)
    (pack / "characters" / f"{FRIEND_ID}.json").write_text(friend, encoding="utf-8")


def _every_line(section):
    """一段台词里的每一句：(栏目, 小栏目, 台词)。单句的见面话、列表的事件栏、分组的每一小栏都走到。"""
    for column, value in section.items():
        if isinstance(value, str):
            yield column, "", value
        elif isinstance(value, list):
            for text in value:
                yield column, "", text
        elif isinstance(value, dict):
            for sub, texts in value.items():
                if isinstance(texts, list):
                    for text in texts:
                        yield column, sub, text


def _pack_lines(pack_id):
    """一个包里所有台词文件里的每一句：(文件名, 语言, 栏目, 小栏目, 台词)。"""
    for name in LINE_FILES:
        for lang, section in _lines(pack_id, name).items():
            for column, sub, text in _every_line(section):
                yield name, lang, column, sub, text


def _column(section, column, sub=""):
    """一段台词里的某一栏（或某个小栏目）里的句子，统一成元组；没写就是空的。"""
    value = section.get(column, {})
    if sub:
        value = value.get(sub, ()) if isinstance(value, dict) else ()
    return (value,) if isinstance(value, str) else tuple(value)


def _is_list_of_lines(value):
    return isinstance(value, list) and bool(value) and all(isinstance(text, str) for text in value)


def _spot(lang, column, sub=""):
    return f"{lang}.{column}{f'.{sub}' if sub else ''}"


def _where(name, lang, column, sub=""):
    return f"lines/{name}.json {_spot(lang, column, sub)}"


def _shape(section):
    """一段台词的形状：{栏目: "一句" | ("列表", 句数) | ("分组", {小栏目: 句数})}。"""
    shape = {}
    for column, value in section.items():
        if isinstance(value, str):
            shape[column] = "一句"
        elif isinstance(value, list):
            shape[column] = ("列表", len(value))
        else:
            shape[column] = ("分组", {sub: len(texts) for sub, texts in value.items()})
    return shape


@pytest.fixture(autouse=True)
def clean_global_state():
    """每个用例前后都把包动过的全局态拍平，用例之间互不污染。"""
    packs.restore_all()
    yield
    packs.restore_all()
    base._REGISTRY.clear()
    base._REGISTRY.update(_SNAPSHOT_REGISTRY)
    base._LINES_SOURCES.clear()
    base._LINES_OVERLAYS.clear()
    sprites._banks.clear()  # 登记过模板角色：精灵图要重建，别拿着旧帧


_SNAPSHOT_REGISTRY = dict(base._REGISTRY)


# ---------------------------------------------------------------- 装得上
@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_manifest_declares_what_an_overlay_pack_needs(pack_id):
    manifest = _read(_pack_dir(pack_id) / "pack.json")
    assert manifest["id"] == pack_id == _pack_dir(pack_id).name
    assert packs.PACK_ID_RE.match(pack_id)
    assert manifest["schema_version"] == packs.SUPPORTED_SCHEMA
    assert manifest["lines_overlay"] is True
    assert manifest["license"] == "MIT"
    assert manifest["author"].strip()
    assert manifest["name"].strip() and manifest["names"]["en"].strip()
    assert manifest["description"].strip()


@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_pack_is_only_data_and_has_every_lines_file(pack_id):
    root = _pack_dir(pack_id)
    files = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != ".DS_Store"  # 访达顺手留下的，不是包的一部分
    )
    assert files == [
        "lines/_default.json",
        "lines/cat.json",
        "lines/duck.json",
        "lines/penguin.json",
        "pack.json",
    ]
    for path in root.rglob("*"):
        if path.is_file() and path.name != ".DS_Store":
            assert path.suffix == ".json", f"{path.name} 不是 JSON：台词包里不放别的文件"
            assert not path.stat().st_mode & 0o111, f"{path.name} 带着可执行权限"


@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_pack_loads_with_an_empty_issue_list(home, pack_id):
    _install(home, pack_id)
    (info,) = packs.scan(home)
    assert (info.id, info.issues) == (pack_id, ())
    assert info.lines_overlay is True
    assert info.display("zh") == info.name and info.display("en") == info.names["en"]
    assert packs.apply(home, [pack_id]) == ()
    assert [pack.id for pack in packs.loaded()] == [pack_id]


def test_both_packs_switch_on_together_without_a_word_of_complaint(home):
    for pack_id in PACK_IDS:
        _install(home, pack_id)
    assert packs.apply(home, PACK_IDS) == ()
    assert [pack.id for pack in packs.loaded()] == list(PACK_IDS)


# ---------------------------------------------------------------- 每一句话
def test_every_line_is_short_clean_and_never_pushes():
    problems = []
    for pack_id in PACK_IDS:
        for name, lang, column, sub, text in _pack_lines(pack_id):
            if not isinstance(text, str):
                problems.append(f"{pack_id}/{_where(name, lang, column, sub)}：这一项不是一句话")
                continue
            rule = broken_rule(lang, text)
            if rule:
                problems.append(f"{pack_id}/{_where(name, lang, column, sub)}：{rule}：{text}")
    assert not problems, "\n" + "\n".join(problems)


@pytest.mark.parametrize("lang", LANGS)
def test_the_word_lists_catch_the_obvious_offenders(lang):
    for text in COUNTEREXAMPLES[lang]:
        assert broken_rule(lang, text), f"这句该拦没拦住：{text}"
    for text in HARMLESS[lang]:
        assert broken_rule(lang, text) is None, f"这句不该拦却拦了：{text}"


@pytest.mark.parametrize("pack_id", PACK_IDS)
@pytest.mark.parametrize("name", LINE_FILES)
def test_zh_and_en_say_the_same_columns(pack_id, name):
    data = _lines(pack_id, name)
    assert set(data) == set(LANGS), f"{name}.json：每个文件只有 zh 和 en 两段"
    assert _shape(data["zh"]) == _shape(data["en"]), f"{name}.json：中英文的栏目、句数要一样"


@pytest.mark.parametrize("pack_id", PACK_IDS)
@pytest.mark.parametrize("name", LINE_FILES)
def test_only_known_columns_are_used(pack_id, name):
    data = _lines(pack_id, name)
    problems = []
    for lang, section in data.items():
        for column, value in section.items():
            where = f"{name}.json {lang}.{column}"
            if column == "greeting":
                if not (isinstance(value, str) and value.strip()):
                    problems.append(f"{where}：见面话是一句话")
            elif column in POOLS:
                if not _is_list_of_lines(value):
                    problems.append(f"{where}：得是一列句子，不能是空的")
            elif column in GROUPS:
                if not isinstance(value, dict) or not value:
                    problems.append(f"{where}：得分小栏目写")
                    continue
                for sub, texts in value.items():
                    if sub not in GROUPS[column]:
                        problems.append(f"{where}.{sub}：没有这个小栏目，写了也不会换")
                    elif not _is_list_of_lines(texts):
                        problems.append(f"{where}.{sub}：得是一列句子，不能是空的")
            else:
                problems.append(f"{where}：没有这个栏目，写了也不会换")
    assert not problems, "\n".join(problems)

    # 三只角色：见面话、闲逛、四组小栏目样样都有。
    # 通用版只有闲逛和四组：见面话是每个角色自己的，落地、入睡那些小动作不归它管。
    wanted = {"idle", *GROUPS} if name == GENERIC else {"greeting", "idle", *GROUPS}
    for lang in LANGS:
        missing = wanted - set(data[lang])
        assert not missing, f"{name}.json {lang} 缺栏目：{sorted(missing)}"


@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_amounts_stay_modest(pack_id):
    problems = []
    for name in LINE_FILES:
        for lang in LANGS:
            section = _lines(pack_id, name)[lang]
            low, high = AMOUNTS["idle"]
            if not low <= len(section["idle"]) <= high:
                problems.append(
                    f"{_where(name, lang, 'idle')}：{len(section['idle'])} 句，要 {low} 到 {high} 句"
                )
            for group, (low, high) in GROUP_AMOUNTS.items():
                subs = section[group]
                for sub, texts in subs.items():
                    if not low <= len(texts) <= high:
                        problems.append(
                            f"{_where(name, lang, group, sub)}：{len(texts)} 句，要 {low} 到 {high} 句"
                        )
                if group in ALL_SUBS_REQUIRED:
                    for sub in sorted(GROUPS[group] - set(subs)):
                        problems.append(f"{_where(name, lang, group, sub)}：还没写")
            if len(section["timed"]) < TIMED_SUBS_AT_LEAST:
                problems.append(
                    f"{_where(name, lang, 'timed')}：只写了 {len(section['timed'])} 个时段"
                )
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_no_line_is_said_twice(pack_id):
    """同一句话只出现一次：换个口癖、换个标点再出现一次也算重复。"""
    seen = {}
    problems = []
    for name, lang, column, sub, text in _pack_lines(pack_id):
        bare = _bare(lang, text)
        if not bare:
            continue
        where = _where(name, lang, column, sub)
        if bare in seen:
            problems.append(f"{where} 和 {seen[bare]} 是同一句：{text}")
        else:
            seen[bare] = where
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_three_characters_do_not_just_swap_the_catchphrase(pack_id):
    """同一件事，三只说的话不能只是换一个语气词。"""
    problems = []
    for lang in LANGS:
        said = {}  # (栏目, 小栏目) -> {角色: {去掉口癖的话}}
        for cid in CHARACTERS:
            for column, sub, text in _every_line(_lines(pack_id, cid)[lang]):
                said.setdefault((column, sub), {}).setdefault(cid, set()).add(_bare(lang, text))
        for (column, sub), by_character in sorted(said.items()):
            firsts = sorted(by_character)
            for index, first in enumerate(firsts):
                for second in firsts[index + 1 :]:
                    same = by_character[first] & by_character[second]
                    if same:
                        problems.append(
                            f"{_where(first, lang, column, sub)} 和 {second} 说了同一句："
                            f"{'、'.join(sorted(same))}"
                        )
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_generic_lines_are_generic_and_stay_under_the_characters(pack_id):
    """通用版不带口癖。它写了的栏目三只角色也都写了：盖上去以后，
    猫猫、鸭鸭、企鹅说的全是自己的话，不会被通用版接走一栏。"""
    problems = []
    for lang in LANGS:
        generic = _lines(pack_id, GENERIC)[lang]
        if "greeting" in generic:
            problems.append(f"_default.json {lang}：通用版不要写 greeting，见面话是每个角色自己的")
        said = [text for _, _, text in _every_line(generic)]
        for text in said:
            if _has_tick(lang, text):
                problems.append(f"_default.json {lang}：通用版带了口癖：{text}")
        for cid in CHARACTERS:
            own = _lines(pack_id, cid)[lang]
            own_lines = {text for _, _, text in _every_line(own)}
            for column, sub, _ in _every_line(generic):
                if not _column(own, column, sub):
                    problems.append(f"{cid}.json 没写 {_spot(lang, column, sub)}：通用版的会顶上来")
            for text in said:
                if text in own_lines:
                    problems.append(f"{cid}.json {lang} 和通用版重复：{text}")
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- 叠上去以后
@pytest.mark.parametrize("pack_id", PACK_IDS)
@pytest.mark.parametrize("lang", LANGS)
def test_written_columns_change_and_the_rest_stays(home, pack_id, lang):
    _install(home, pack_id)
    before = {cid: base.load_lines(cid, lang) for cid in CHARACTERS}
    assert packs.apply(home, [pack_id]) == ()
    for cid in CHARACTERS:
        blob = _lines(pack_id, cid)[lang]
        now = base.load_lines(cid, lang)
        # 写了的：就是包里的
        assert now.idle == tuple(blob["idle"]), f"{cid} {lang} 的 idle 没换成包里的"
        assert now.greeting == blob["greeting"], f"{cid} {lang} 的 greeting 没换成包里的"
        # 没写的小动作：还是这个角色原来的
        for pool in ("land", "sleep", "wake", "owner_back"):
            assert getattr(now, pool) == getattr(before[cid], pool), f"{cid} {lang} 的 {pool} 变了"
            assert getattr(now, pool), f"{cid} {lang} 的 {pool} 一句都不剩了"
        # 分组：写了的小栏目换成包里的，没写的留着
        for group in GROUPS:
            written = {sub: tuple(texts) for sub, texts in blob[group].items()}
            expected = {**dict(getattr(before[cid], group)), **written}
            assert dict(getattr(now, group)) == expected, f"{cid} {lang} 的 {group} 不对"


@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_switching_the_pack_off_puts_everything_back(home, pack_id):
    _install(home, pack_id)
    before = {(cid, lang): base.load_lines(cid, lang) for cid in CHARACTERS for lang in LANGS}
    assert packs.apply(home, [pack_id]) == ()
    assert packs.apply(home, ()) == ()
    assert packs.loaded() == ()
    for (cid, lang), lines in before.items():
        assert base.load_lines(cid, lang) == lines, f"关掉以后 {cid} {lang} 没有恢复"


@pytest.mark.parametrize("pack_id", PACK_IDS)
@pytest.mark.parametrize("lang", LANGS)
def test_generic_lines_reach_a_character_without_its_own_file(home, pack_id, lang):
    """别人用角色包做的角色，在台词包里没有专属文件：它说的是通用版的闲逛，
    见面话和落地、入睡还是它自己的。"""
    _install(home, pack_id)
    _install_friend(home)
    assert packs.apply(home, [pack_id, FRIEND_PACK]) == ()
    generic = _lines(pack_id, GENERIC)[lang]
    own = A_TEMPLATE_FRIEND["lines"][lang]
    now = base.load_lines(FRIEND_ID, lang)
    assert now.idle == tuple(generic["idle"]), "没有专属文件的角色没拿到通用版的闲逛"
    assert now.greeting == own["greeting"]
    assert now.land == tuple(own["land"])
    assert now.timed, "通用版写了时段，它也该拿到"


# ---------------------------------------------------------------- README 照着做得通
def _readme_examples():
    """README 里可照抄的两段 JSON：pack.json 和 lines/duck.json，按出现的先后。"""
    text = README.read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", text, flags=re.S)
    assert len(blocks) == 2, "README 里应当正好有两段可照抄的 JSON：pack.json 和 lines/duck.json"
    return [json.loads(block) for block in blocks]


def test_following_the_readme_word_for_word_makes_a_working_pack(home):
    manifest, blob = _readme_examples()
    pack_id = manifest["id"]
    # README：「必须和文件夹的名字一模一样」「主目录/packs/包id/pack.json」，台词放在 lines/ 下
    assert pack_id and packs.PACK_ID_RE.match(pack_id)
    root = home / "packs" / pack_id
    (root / "lines").mkdir(parents=True)
    (root / "pack.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    duck = json.dumps(blob, ensure_ascii=False)
    (root / "lines" / "duck.json").write_text(duck, encoding="utf-8")

    (info,) = packs.scan(home)
    assert (info.id, info.name, info.issues) == (pack_id, manifest["name"], ())
    before = {cid: base.load_lines(cid, "zh") for cid in CHARACTERS}
    assert packs.apply(home, [pack_id]) == ()
    after = base.load_lines("duck", "zh")
    assert after.idle == tuple(blob["zh"]["idle"])  # 写了的换了
    assert after.greeting == before["duck"].greeting  # 没写的照旧
    assert after.sleep == before["duck"].sleep and after.land == before["duck"].land
    assert base.load_lines("duck", "en").idle == tuple(blob["en"]["idle"])
    for other in ("cat", "penguin"):  # 只写了 duck.json，别的角色一句话都没变
        assert base.load_lines(other, "zh") == before[other]


def test_readme_examples_keep_the_rules():
    manifest, blob = _readme_examples()
    assert manifest["lines_overlay"] is True
    assert manifest["author"].strip() and manifest["license"].strip()
    low, high = AMOUNTS["idle"]
    assert set(blob) == set(LANGS) and set(blob["zh"]) == set(blob["en"]) == {"idle"}
    assert low <= len(blob["zh"]["idle"]) <= high, "例子自己就得合乎它说的数量"
    for lang, section in blob.items():
        for _, _, text in _every_line(section):
            rule = broken_rule(lang, text)
            assert rule is None, f"README 的例句坏了规矩（{rule}）：{text}"


def test_readme_explains_every_column_and_lists_both_packs():
    text = README.read_text(encoding="utf-8")
    for column in ("greeting", *POOLS, *GROUPS):
        assert f"`{column}`" in text, f"README 的栏目对照表漏了 {column}"
    for subs in GROUPS.values():
        for sub in sorted(subs):
            assert f"`{sub}`" in text, f"README 的栏目对照表漏了小栏目 {sub}"
    for name in LINE_FILES:
        assert f"{name}.json" in text, f"README 没说 {name}.json 是干什么的"
    for pack_id in PACK_IDS:
        assert f"`{pack_id}/`" in text, "README 开头的表要列出两个官方包和它们的位置"
