import json
from pathlib import Path

import pytest

from imagegen import prompts
from imagegen.errors import ImagegenError

ROOT = Path(__file__).parent.parent


def write(tmp_path, data):
    path = tmp_path / "p.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return path


@pytest.mark.parametrize("shape", prompts.SHAPES)
@pytest.mark.parametrize("long_side", [None, 1024, 1536, 2048])
def test_dimensions_keep_the_shape(shape, long_side):
    width, height = prompts.dimensions(shape, long_side)
    assert width % 16 == height % 16 == 0
    assert width / height == pytest.approx(prompts.SHAPES[shape], rel=0.03)
    if long_side:
        assert max(width, height) == long_side
    else:
        assert width * height == pytest.approx(1024 * 1024, rel=0.04)


@pytest.mark.parametrize("size", [0, 255, 2049, "1024", True, 1024.5])
def test_bad_sizes_are_refused(size):
    with pytest.raises(ImagegenError):
        prompts.dimensions("square", size)


def test_v4_sample_files_still_load():
    simple = prompts.load(ROOT / "simple_prompts.json", 42)
    assert len(simple) == 5 and {(j.width, j.height) for j in simple} == {(1024, 1024)}
    posters = {j.name: (j.width, j.height) for j in prompts.load(ROOT / "sample_poster_prompts.json", 42)}
    assert posters["ocean_waves_landscape"] == (1536, 1024)
    assert posters["flower_garden_cinematic"] == (1536, 656)


def test_overrides_and_own_seed(tmp_path):
    path = write(tmp_path, {"a": {"prompt": "x", "aspect_ratio": "portrait", "seed": 7}, "b": "y"})
    a, b = prompts.load(path, 42, shape="landscape_wide", long_side=1280)
    assert (a.width, a.height, a.seed) == (1280, 720, 7)
    assert b.seed == 42


def test_names_stay_in_their_folder():
    for name in ("../../etc/x", "a/b", "a\\b", "..", "", "C:evil"):
        assert "/" not in prompts.safe_name(name) and "\\" not in prompts.safe_name(name)
        assert prompts.safe_name(name) not in ("", ".", "..")
    assert prompts.safe_name("café 日本") == "café_日本"


@pytest.mark.parametrize(
    "data",
    [
        "{", "[]", "{}", {"a": ""}, {"a": {}}, {"a": 3}, {"a": {"prompt": "x", "seed": -1}},
        {"a": {"prompt": "x", "aspect_ratio": "round"}}, {"a b": "x", "a_b": "y"}, {"Cat": "x", "cat": "y"},
    ],
)  # fmt: skip
def test_bad_files_are_explained(tmp_path, data):
    with pytest.raises(ImagegenError, match="p.json"):
        prompts.load(write(tmp_path, data), 42)


def test_missing_file(tmp_path):
    with pytest.raises(ImagegenError, match="Can't read"):
        prompts.load(tmp_path / "no.json", 42)
