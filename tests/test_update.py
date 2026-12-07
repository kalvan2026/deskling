"""检查更新的测试：版本比较、release 解析、网络失败各走一遍。

全程不联网：urllib 的 opener 用假对象代替，见 check_for_update 的测试。
"""

import io
import json
import urllib.error
from pathlib import Path

import pytest

from deskling.core.config import config_from_dict, settings_values
from deskling.core.update import (
    AUTO_CHECK_FILE,
    AUTO_CHECK_FIRST_SEC,
    AUTO_CHECK_INTERVAL_SEC,
    RELEASES_URL,
    UpdateError,
    auto_check_delay,
    auto_check_due,
    check_for_update,
    parse_release,
    read_last_attempt,
    version_key,
    write_last_attempt,
)


# ---------------------------------------------------------------- 版本比较
@pytest.mark.parametrize(
    "version,expected",
    [
        ("0.1.0", (0, 1, 0)),
        ("0.2.0.dev0", (0, 2, 0)),  # 预发布后缀丢掉
        ("v0.3.0", (0, 3, 0)),  # tag 形式直接进来也认
        ("0.2", (0, 2, 0)),  # 位数不齐补零
        ("1.0.0", (1, 0, 0)),
        ("乱写的", (0, 0, 0)),  # 解析不出来就当最早的一版，不至于崩
    ],
)
def test_version_key(version, expected):
    assert version_key(version) == expected


def test_version_key_orders_correctly():
    assert version_key("0.10.0") > version_key("0.9.0")  # 不是字符串比较
    assert version_key("0.2.0") > version_key("0.1.9")
    assert version_key("0.1.0") == version_key("0.1.0")


# ---------------------------------------------------------------- 解析 release
def release_json(tag="v0.2.0", url="https://github.com/kalvan2026/deskling/releases/tag/v0.2.0"):
    return {"tag_name": tag, "html_url": url}


def test_parse_release_detects_update():
    info = parse_release(release_json("v0.2.0"), current="0.1.0")
    assert info.latest == "0.2.0"  # v 前缀剥掉
    assert info.has_update
    assert info.url.startswith("https://github.com/kalvan2026/deskling/releases")


def test_parse_release_up_to_date():
    info = parse_release(release_json("v0.1.0"), current="0.1.0")
    assert not info.has_update
    # 本地是预发布版，官方的正式版还没发出来：不算有更新
    assert not parse_release(release_json("v0.2.0"), current="0.2.0.dev0").has_update


def test_parse_release_without_tag():
    with pytest.raises(UpdateError):
        parse_release({"html_url": "https://example.com"})


# ---------------------------------------------------------------- 网络检查
def fake_opener(payload=None, error=None):
    """造一个能替代 urllib.request.urlopen 的假对象。"""

    class Resp:
        def read(self):
            return json.dumps(payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener(req, timeout=None):
        if error is not None:
            raise error
        return Resp()

    return opener


def test_check_for_update_finds_new_version():
    info = check_for_update(current="0.1.0", opener=fake_opener(release_json("v0.2.0")))
    assert info.has_update
    assert info.latest == "0.2.0"
    assert info.url  # 页面地址一直在，哪怕没有更新也让人能看到 Release 页


def test_check_for_update_swallows_url_error():
    with pytest.raises(UpdateError):
        check_for_update(opener=fake_opener(error=urllib.error.URLError("断网了")))


def test_check_for_update_treats_404_as_no_release_yet():
    error = urllib.error.HTTPError(RELEASES_URL, 404, "Not Found", {}, io.BytesIO(b""))
    with pytest.raises(UpdateError):
        check_for_update(opener=fake_opener(error=error))


def test_check_for_update_bad_json():
    class Resp:
        def read(self):
            return b"<html>not json</html>"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener(req, timeout=None):
        return Resp()

    with pytest.raises(UpdateError):
        check_for_update(opener=opener)


# ---------------------------------------------------------------- 配置
def test_auto_check_defaults_to_off():
    cfg = config_from_dict({})
    assert cfg.update.auto_check is False  # 联网的动作默认不做


def test_auto_check_round_trip():
    cfg = config_from_dict({"update": {"auto_check": True}})
    assert cfg.update.auto_check is True
    assert settings_values(cfg)["update"] == {"auto_check": True}


def test_unknown_update_key_warns():
    cfg = config_from_dict({"update": {"auto_check": True, "interval": 5}})
    assert any("update.interval" in w for w in cfg.warnings)


# ---------------------------------------------------------------- 自动检查：一天最多问一次
DAY = 24 * 3600.0
MONDAY = 1_900_000_000.0  # 一个随便挑的时刻


def test_auto_check_asks_two_minutes_after_it_is_first_switched_on():
    assert auto_check_due(0, MONDAY)  # 从没问过
    assert auto_check_delay(0, MONDAY) == AUTO_CHECK_FIRST_SEC


def test_auto_check_leaves_a_whole_day_between_two_asks():
    assert not auto_check_due(MONDAY - DAY + 60, MONDAY)  # 差一分钟才够一天
    assert auto_check_due(MONDAY - DAY, MONDAY)
    assert auto_check_due(MONDAY - 3 * DAY, MONDAY)
    # 一小时前刚问过就重启了：等到够 24 小时，不是从现在起再数一天
    assert auto_check_delay(MONDAY - 3600, MONDAY) == DAY - 3600


def test_auto_check_still_waits_for_the_network_when_the_day_is_almost_up():
    assert auto_check_delay(MONDAY - DAY + 30, MONDAY) == AUTO_CHECK_FIRST_SEC


def test_auto_check_when_the_clock_has_gone_backwards():
    last = MONDAY + 3 * DAY  # 时针拨回去三天：记下来的时刻跑到了未来
    assert not auto_check_due(last, MONDAY)
    # 不认这个未来时刻（不然一天都问不了），但也不马上问：最多等一天
    assert auto_check_delay(last, MONDAY) == AUTO_CHECK_INTERVAL_SEC


def test_the_stamp_is_one_timestamp_and_nothing_else(tmp_path):
    stamp = tmp_path / "cache" / AUTO_CHECK_FILE
    assert read_last_attempt(stamp) == 0  # 还没问过：文件不在
    assert write_last_attempt(stamp, MONDAY + 0.5)
    assert read_last_attempt(stamp) == MONDAY + 0.5
    assert json.loads(stamp.read_text(encoding="utf-8")) == {"checked_at": MONDAY + 0.5}
    assert [p.name for p in stamp.parent.iterdir()] == [AUTO_CHECK_FILE]  # 临时文件没留下


@pytest.mark.parametrize(
    "text", ["", "不是 JSON", '{"checked_at": "昨天"}', "{}", '{"checked_at": -5}', "[1, 2]"]
)
def test_a_stamp_that_cannot_be_read_counts_as_never_asked(tmp_path, text):
    stamp = tmp_path / AUTO_CHECK_FILE
    stamp.write_text(text, encoding="utf-8")
    assert read_last_attempt(stamp) == 0


def test_a_stamp_that_cannot_be_written_is_not_an_error(tmp_path, monkeypatch):
    def refuse(self, *args, **kwargs):
        raise OSError("磁盘满了")

    monkeypatch.setattr(Path, "write_text", refuse)
    assert write_last_attempt(tmp_path / "cache" / AUTO_CHECK_FILE, MONDAY) is False
