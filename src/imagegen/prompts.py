"""Prompt files, picture shapes and file names."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from imagegen.errors import ImagegenError

SHAPES: dict[str, float] = {
    "square": 1.0,
    "portrait": 2 / 3,
    "portrait_wide": 3 / 4,
    "phone": 9 / 16,
    "landscape": 3 / 2,
    "landscape_wide": 16 / 9,
    "cinematic": 21 / 9,
}
MULTIPLE = 16  # every model here works in 16-pixel blocks
MIN_SIDE, MAX_SIDE = 256, 2048
DEFAULT_PIXELS = 1024 * 1024


@dataclass(frozen=True)
class Job:
    name: str
    prompt: str
    width: int
    height: int
    seed: int


def dimensions(shape: str, long_side: int | None = None) -> tuple[int, int]:
    """Width and height. Without a long side, every shape gets about one megapixel, where these models do best."""
    if shape not in SHAPES:
        raise ImagegenError(f"Unknown shape '{shape}'. Choose from: {', '.join(SHAPES)}.")
    ratio = SHAPES[shape]
    if long_side is None:
        width, height = math.sqrt(DEFAULT_PIXELS * ratio), math.sqrt(DEFAULT_PIXELS / ratio)
    else:
        if isinstance(long_side, bool) or not isinstance(long_side, int) or not MIN_SIDE <= long_side <= MAX_SIDE:
            raise ImagegenError(f"The size must be a whole number from {MIN_SIDE} to {MAX_SIDE} pixels.")
        width, height = (long_side, long_side / ratio) if ratio >= 1 else (long_side * ratio, long_side)
    return tuple(max(MIN_SIDE, round(side / MULTIPLE) * MULTIPLE) for side in (width, height))  # type: ignore


def shape_of(width: object, height: object) -> str | None:
    """The shape a picture of this size was made with, if it is one of ours."""
    if not isinstance(width, int) or not isinstance(height, int):
        return None
    for long_side in (None, max(width, height)):
        for shape in SHAPES:
            try:
                if dimensions(shape, long_side) == (width, height):
                    return shape
            except ImagegenError:
                return None
    return None


def safe_name(text: str, limit: int = 60) -> str:
    """A file name that stays in its folder on every system."""
    name = re.sub(r"[^\w\-]+", "_", text, flags=re.UNICODE).strip("_")[:limit].rstrip("_")
    return name or "image"


def load(path: Path, seed: int, shape: str | None = None, long_side: int | None = None) -> list[Job]:
    """Read a prompt file. `shape` and `long_side` override what the file says.

    Two forms, which can be mixed:
      {"name": "prompt text"}
      {"name": {"prompt": "text", "aspect_ratio": "portrait", "base_resolution": 1024, "seed": 7}}
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ImagegenError(f"Can't read {path}: {e.strerror}.") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ImagegenError(f"{path} isn't valid JSON: {e}.") from None
    if not isinstance(data, dict) or not data:
        raise ImagegenError(f'{path} needs at least one entry like {{"name": "prompt text"}}.')
    jobs: dict[str, Job] = {}
    for key, value in data.items():
        entry = {"prompt": value} if isinstance(value, str) else value
        if not isinstance(entry, dict) or not isinstance(entry.get("prompt"), str) or not entry["prompt"].strip():
            raise ImagegenError(f"'{key}' in {path} has no prompt text.")
        own_seed = entry.get("seed", seed)
        if isinstance(own_seed, bool) or not isinstance(own_seed, int) or not 0 <= own_seed < 2**32:
            raise ImagegenError(f"'{key}' in {path}: the seed must be a whole number from 0 to 4294967295.")
        try:
            width, height = dimensions(
                shape or entry.get("aspect_ratio") or "square", long_side or entry.get("base_resolution")
            )
        except ImagegenError as e:
            raise ImagegenError(f"'{key}' in {path}: {e}") from None
        name = safe_name(key, limit=120)
        # Compared without case: macOS and Windows treat Cat.png and cat.png as one file
        if name.lower() in jobs:
            raise ImagegenError(f"Two entries in {path} would both be saved as {name}.png. Rename '{key}'.")
        jobs[name.lower()] = Job(name, entry["prompt"].strip(), width, height, own_seed)
    return list(jobs.values())
