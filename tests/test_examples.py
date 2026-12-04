"""examples/ 里的示例必须一直能跑：它们是别人照着抄的范本。"""

import importlib.util
import random
from pathlib import Path

import pytest
from conftest import Clock, Recorder, drive

from deskling.audio import synth
from deskling.behavior.sim import Bounds, PetSim
from deskling.characters import base, get, ids
from deskling.layout import SH, SW
from deskling.render.poses import STATES
from deskling.render.sprites import SCALE, SpriteBank

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "characters"
SCREEN = Bounds(0, 1919, 1079)


def load_example(name="mochi"):
    """按路径导入 examples/characters/<name>.py。模块导入的过程就会把角色登记进去。"""
    spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cleanup():
    yield
    base._REGISTRY.pop("mochi", None)
    synth._RECIPES.pop("mochi", None)


def test_example_character_is_valid_and_renders_everywhere(qapp, cleanup):
    example = load_example()
    assert example.MOCHI is get("mochi")
    assert "mochi" in ids()
    assert get("mochi").check() == []  # 自检：id、形态、台词都齐全

    bank = SpriteBank.build([get("mochi")])
    for variant in get("mochi").variant_ids:
        for state in STATES:  # 每个状态、每种形态都画得出一帧
            frames = bank.frames("mochi", variant, state, flipped=True)
            assert frames, (variant, state)
            assert all(
                frame.width() == SW * SCALE and frame.height() == SH * SCALE for frame in frames
            )


def test_example_character_works_inside_the_sim(cleanup):
    clock, rec = Clock(), Recorder()
    load_example()
    sim = PetSim("mochi", "f", sink=rec, rng=random.Random(1), clock=clock)
    sim.PAUSE_CHANCE = 0.0
    sim.place_at(960, SCREEN.bottom + 1)
    sim.set_state("walk", now=clock())
    drive(sim, clock, SCREEN, 3.0)
    assert SCREEN.left <= sim.x <= SCREEN.right  # 会走

    sim.manual_sleep(now=clock())  # 每种事件的台词都拿得到
    assert rec.said[-1] in get("mochi").lines.sleep
    assert sim.pat(66, 98, now=clock()) and rec.said[-1] in get("mochi").lines.wake


def test_example_registers_a_sound_recipe(cleanup, tmp_path):
    load_example()
    assert synth.synth_wav(tmp_path / "mochi.wav", "mochi")
    assert (tmp_path / "mochi.wav").stat().st_size > 1000


def test_examples_can_all_be_imported(cleanup):
    """examples/ 下每个 .py 都能导入并通过自检。"""
    for path in sorted(EXAMPLES.glob("*.py")):
        module = load_example(path.stem)
        assert module.__name__ and path.stem.isidentifier()
