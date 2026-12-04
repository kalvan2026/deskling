"""检查更新的测试：版本比较、release 解析、网络失败各走一遍。

全程不联网：urllib 的 opener 用假对象代替，见 check_for_update 的测试。
"""

import io
import json
import urllib.error

import pytest

from deskling.core.config import config_from_dict, settings_values
from deskling.core.update import (
    RELEASES_URL,
    UpdateError,
    check_for_update,
    parse_release,
    version_key,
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
