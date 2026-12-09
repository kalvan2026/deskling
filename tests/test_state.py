"""存档：读写、旧格式兼容、原子写、领养时间。"""

import json

from deskling.state import PetState, StateStore, file_time


class Clock:
    def __init__(self, start=1_793_000_000.0):
        self.now = start

    def __call__(self):
        return self.now


def test_roundtrip(tmp_path):
    store = StateStore(tmp_path / "pet.json", clock=Clock())
    state = PetState(character="duck", variant="m", muted=True)
    assert store.save(state) is True
    loaded = store.load()
    assert (loaded.character, loaded.variant, loaded.muted) == ("duck", "m", True)
    assert loaded.adopted_at == state.adopted_at and loaded.adopted_at


def test_saved_file_is_the_documented_format(tmp_path):
    store = StateStore(tmp_path / "pet.json", clock=Clock())
    store.save(PetState(character="cat", variant="f", muted=False))
    data = json.loads((tmp_path / "pet.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == 2
    assert data["pet"] == {"character": "cat", "variant": "f"}
    assert data["sound"] == {"muted": False}
    assert set(data) == {"schema_version", "adopted_at", "updated_at", "pet", "sound"}


def test_legacy_flat_format_is_still_read(tmp_path):
    path = tmp_path / "pet.json"
    path.write_text('{"species": "duck", "sex": "m", "muted": true}', encoding="utf-8")
    state = StateStore(path).load()
    assert (state.character, state.variant, state.muted) == ("duck", "m", True)
    assert state.adopted_at is None  # 旧存档没有领养时间


def test_unknown_character_or_variant_falls_back(tmp_path):
    path = tmp_path / "pet.json"
    store = StateStore(path)

    def load(raw):
        path.write_text(json.dumps(raw), encoding="utf-8")
        return store.load()

    state = load({"pet": {"character": "dragon", "variant": "f"}})
    assert state.character == "duck" and state.variant == "f"  # 角色没了：回到默认
    assert load({"pet": {"character": "cat", "variant": "x"}}).variant == "f"
    assert load({"pet": {"character": "cat", "variant": None}}).variant == "f"


def test_missing_or_broken_file_gives_defaults(tmp_path):
    path = tmp_path / "pet.json"
    assert StateStore(path).exists() is False
    assert StateStore(path).load() == PetState()
    for junk in ("{not json", "[]", "", "比"):
        path.write_text(junk, encoding="utf-8")
        assert StateStore(path).load() == PetState(), junk


def test_future_fields_are_ignored_and_missing_ones_default(tmp_path):
    path = tmp_path / "pet.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 99,
                "bond_level": 7,
                "pet": {"character": "duck", "variant": "m", "hat": "草帽"},
                "sound": {},
            }
        ),
        encoding="utf-8",
    )
    state = StateStore(path).load()
    assert (state.character, state.variant, state.muted) == ("duck", "m", False)


def test_save_is_atomic_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / "nested" / "pet.json"
    store = StateStore(path, clock=Clock())
    assert store.save(PetState()) is True
    assert path.is_file()
    assert sorted(p.name for p in path.parent.iterdir()) == ["pet.json"]
    assert path.read_text(encoding="utf-8").endswith("\n")


def test_adoption_time_is_written_once_and_never_changed(tmp_path):
    clock = Clock()
    store = StateStore(tmp_path / "pet.json", clock=clock)
    state = PetState()
    store.save(state)
    first = state.adopted_at
    assert first
    clock.now += 86400 * 100
    store.save(state)
    assert state.adopted_at == first  # 一百天后还是当初那天
    assert state.updated_at != first


def test_migrated_saves_can_get_a_backdated_adoption(tmp_path):
    clock = Clock()
    store = StateStore(tmp_path / "pet.json", clock=clock)
    state = PetState(character="duck")
    store.save(state, adopted=1_700_000_000.0)
    import time

    assert state.adopted_at == time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(1_700_000_000.0))


def test_file_time_of_an_existing_file(tmp_path):
    path = tmp_path / "pet.json"
    path.write_text("x", encoding="utf-8")
    assert file_time(path) is not None and file_time(path) > 0
    assert file_time(tmp_path / "nope") is None


def test_unwritable_location_is_reported_not_raised(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError("只读文件系统")

    store = StateStore(tmp_path / "pet.json", clock=Clock())
    monkeypatch.setattr("deskling.state.store.os.replace", refuse)
    assert store.save(PetState()) is False


def test_state_dataclass_is_independent_per_load(tmp_path):
    path = tmp_path / "pet.json"
    store = StateStore(path, clock=Clock())
    store.save(PetState(character="cat"))
    a, b = store.load(), store.load()
    a.character = "duck"
    assert b.character == "cat"


# ---------------------------------------------------------------- 名字、领养办过没有
def test_the_name_is_written_only_when_there_is_one(tmp_path):
    path = tmp_path / "pet.json"
    store = StateStore(path, clock=Clock())
    state = PetState(character="cat", variant="f", name="皮皮")
    store.save(state)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["pet"] == {"character": "cat", "variant": "f", "name": "皮皮"}
    assert store.load() == state
    state.name = ""  # 改名的小窗里清空了：以后还按形态叫
    store.save(state)
    assert json.loads(path.read_text(encoding="utf-8"))["pet"] == {
        "character": "cat",
        "variant": "f",
    }
    assert store.load() == state


def test_a_hand_edited_name_is_cleaned_up_and_cut_short(tmp_path):
    path = tmp_path / "pet.json"

    def name_of(raw):
        path.write_text(json.dumps({"pet": {"character": "cat", "name": raw}}), encoding="utf-8")
        return StateStore(path).load().name

    assert name_of("  皮皮\t ") == "皮皮"
    assert name_of("皮 皮\n") == "皮 皮", "中间的空白收成一个空格"
    assert name_of("一二三四五六七八九十" * 2) == "一二三四五六七八九十" + "一二三四五六"
    for odd in (123, None, ["皮皮"], {"a": 1}):
        assert name_of(odd) == "", "不是一串字的就当没起"


def test_an_old_save_without_the_mark_counts_as_already_introduced(tmp_path):
    """老用户升级上来：存档里没有这一项，领养那一场不再来。只有明明白白写成 false
    才算还没办过。"""
    path = tmp_path / "pet.json"

    def introduced(raw):
        path.write_text(json.dumps(raw), encoding="utf-8")
        return StateStore(path).load().introduced

    assert introduced({"pet": {"character": "cat", "variant": "f"}}) is True
    assert introduced({"species": "cat", "sex": "f"}), "平铺的老格式更是办过了"
    for odd in ("no", "false", 0, None, []):
        assert introduced({"pet": {"character": "cat", "introduced": odd}}) is True, odd
    assert introduced({"pet": {"character": "cat", "introduced": False}}) is False


def test_the_mark_is_written_only_while_the_ceremony_has_not_happened(tmp_path):
    path = tmp_path / "pet.json"
    store = StateStore(path, clock=Clock())
    state = PetState(character="cat", variant="f")
    state.introduced = False
    store.save(state)
    pet = json.loads(path.read_text(encoding="utf-8"))["pet"]
    assert pet == {"character": "cat", "variant": "f", "introduced": False}
    assert store.load() == state
    state.introduced = True  # 办过了
    store.save(state)
    pet = json.loads(path.read_text(encoding="utf-8"))["pet"]
    assert pet == {"character": "cat", "variant": "f"}, "办过了这一项就没了"
    assert store.load() == state
