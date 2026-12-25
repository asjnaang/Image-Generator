"""Runs jobs through models: weights, engine, pictures, and what to do when one of them fails."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from imagegen import catalog, engines, weights
from imagegen.catalog import Model
from imagegen.errors import Cancelled, ImagegenError
from imagegen.hardware import Machine
from imagegen.prompts import Job

RECIPE = "imagegen"  # PNG text field with the settings that made the picture


@dataclass
class Picture:
    model: str
    job: Job
    path: Path
    status: str  # "made", "kept" or "failed"
    seconds: float = 0.0
    error: str = ""


@dataclass
class Events:
    """What a front end hears about. Every hook is optional."""

    model: Callable[[Model, str, catalog.Weights, bool], None] = lambda model, level, w, download: None
    shrinking: Callable[[Model, catalog.Weights], None] = lambda model, w: None
    loading: Callable[[Model], None] = lambda model: None
    start: Callable[[Model, Job, int, int], None] = lambda model, job, number, count: None
    step: Callable[[int, int], None] = lambda step, steps: None
    done: Callable[[Picture], None] = lambda picture: None


def prepare(model: Model, source: catalog.Weights, engine: str, events: Events, refresh: bool = False) -> Path:
    """The folder to load from: downloaded, and made smaller once where the catalog asks for that."""
    folder = weights.ensure(source, model.name, engine, refresh=refresh)
    if source.kept_as and not weights.kept(source):
        events.shrinking(model, source)
        return weights.keep_smaller(source, model.name, lambda to: engines.save_smaller(model, source, folder, to))
    weights.drop_original(source)  # still there if the last run was cut off just before this
    return folder


@dataclass
class Studio:
    """Keeps the last model loaded, so the next picture with it starts at once."""

    machine: Machine
    events: Events = field(default_factory=Events)
    agreed: set[str] = field(default_factory=set)  # restricted models whose terms the person agreed to
    _key: tuple[str, str] | None = None
    _engine: engines.Engine | None = None

    def engine(self, model: Model, precision: str | None) -> tuple[engines.Engine, str]:
        level, source = catalog.choose(model, self.machine.ram_gb, self.machine.engine, precision)
        if self._engine and self._key == (model.key, level):
            return self._engine, level
        missing = weights.local(source) is None
        if missing and model.restricted and model.key not in self.agreed:
            raise ImagegenError(f"{model.terms}\nTo agree and download it: imagegen download {model.key}")
        self.close()  # before loading the next one: two models at once may not fit
        self.events.model(model, level, source, missing)
        folder = prepare(model, source, self.machine.engine, self.events)
        self.events.loading(model)
        self._engine, self._key = engines.create(self.machine.engine, model, folder), (model.key, level)
        return self._engine, level

    def close(self) -> None:
        if self._engine:
            self._engine.close()
        self._engine = self._key = None

    def run(
        self,
        models: list[Model],
        jobs: list[Job],
        path_for: Callable[[Model, Job], Path],
        precision: str | None = None,
        overwrite: bool = False,
    ) -> list[Picture]:
        pictures: list[Picture] = []

        def report(picture: Picture) -> None:
            pictures.append(picture)
            self.events.done(picture)

        for model in models:
            todo = []
            for number, job in enumerate(jobs, 1):
                path = path_for(model, job)
                if not overwrite and self._made_before(model, job, path, precision):
                    report(Picture(model.key, job, path, "kept"))
                else:
                    todo.append((number, job, path))
            if not todo:
                continue
            try:
                engine, level = self.engine(model, precision)
            except Cancelled:
                raise
            except Exception as e:
                self.close()
                for _, job, path in todo:
                    report(Picture(model.key, job, path, "failed", error=_reason(e)))
                continue
            for number, job, path in todo:
                self.events.start(model, job, number, len(jobs))
                began = time.monotonic()
                try:
                    image = engine.generate(job.prompt, job.width, job.height, job.seed, self.events.step)
                    save(image, path, recipe(model, level, job))
                except Cancelled:
                    raise
                except Exception as e:
                    report(Picture(model.key, job, path, "failed", time.monotonic() - began, _reason(e)))
                else:
                    report(Picture(model.key, job, path, "made", time.monotonic() - began))
        return pictures

    def _made_before(self, model: Model, job: Job, path: Path, precision: str | None) -> bool:
        if not path.exists():
            return False
        try:
            level, _ = catalog.choose(model, self.machine.ram_gb, self.machine.engine, precision)
        except ImagegenError:
            return False
        return read_recipe(path) == recipe(model, level, job)


def _reason(error: Exception) -> str:
    text = str(error).strip()
    return text if isinstance(error, ImagegenError) else f"{type(error).__name__}: {text}" if text else repr(error)


def recipe(model: Model, level: str, job: Job) -> dict[str, object]:
    return {
        "model": model.key,
        "precision": level,
        "prompt": job.prompt,
        "width": job.width,
        "height": job.height,
        "seed": job.seed,
        "steps": model.steps,
    }


def save(image, path: Path, made_with: dict[str, object]) -> None:
    """Write the PNG with its recipe inside. The final name appears only once the file is whole."""
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_itxt(RECIPE, json.dumps(made_with, ensure_ascii=False))
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.part")
    image.save(part, format="PNG", pnginfo=info)
    os.replace(part, path)


def read_recipe(path: Path) -> dict[str, object] | None:
    from PIL import Image

    try:
        with Image.open(path) as image:
            found = json.loads(image.info.get(RECIPE, "null"))
    except (OSError, ValueError, SyntaxError):
        return None
    return found if isinstance(found, dict) else None


def compare_page(pictures: Iterable[Picture], jobs: list[Job], models: list[Model], folder: Path) -> Path:
    """One page with a row per prompt and a column per model."""
    from html import escape
    from urllib.parse import quote

    found = {(p.model, p.job.name): p for p in pictures}
    rows = []
    for job in jobs:
        cells = []
        for model in models:
            p = found.get((model.key, job.name))
            if p and p.status != "failed":
                link = quote(p.path.relative_to(folder).as_posix())
                note = f"{p.seconds:.0f} s" if p.status == "made" else ""
                cells.append(f'<td><a href="{link}"><img loading="lazy" src="{link}" alt=""></a><small>{note}</small>')
            else:
                cells.append(f"<td><small>{escape(p.error) if p else 'not made'}</small>")
        rows.append(f"<tr><th>{escape(job.name)}<p>{escape(job.prompt)}</p>{''.join(cells)}")
    page = folder / "compare.html"
    page.write_text(
        "<!doctype html><meta charset=utf-8><title>Model comparison</title><style>"
        ":root{color-scheme:light dark}body{font:15px system-ui;margin:24px}table{border-spacing:12px}"
        "th{text-align:left;vertical-align:top;max-width:240px}th p{font-weight:400;font-size:13px;opacity:.7}"
        "td{vertical-align:top}img{width:320px;border-radius:8px;display:block}small{opacity:.7}</style>"
        f"<h1>Model comparison</h1><table><tr><td>{''.join(f'<th>{escape(m.name)}' for m in models)}"
        f"{''.join(rows)}</table>\n",
        encoding="utf-8",
    )
    return page
