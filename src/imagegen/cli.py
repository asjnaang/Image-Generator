"""Command line: imagegen "a red fox", imagegen batch prompts.json, imagegen ui."""

from __future__ import annotations

import argparse
import os
import random
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from imagegen import __version__, catalog, hardware, prompts, weights
from imagegen.catalog import LEVELS, Model
from imagegen.errors import Cancelled, ImagegenError
from imagegen.runner import Events, Picture, Studio, compare_page, prepare

COMMANDS = ("make", "batch", "ui", "models", "download")
HELP = """\
Make pictures from words, on your own machine.

  imagegen "a red fox in the snow"             one picture
  imagegen "a red fox" -n 4 --shape landscape  four tries, wide
  imagegen batch prompts.json                  every prompt in a file
  imagegen batch prompts.json -m all           the same prompts through every open model, side by side
  imagegen ui                                  the same in your browser
  imagegen models                              what fits this machine
  imagegen download all                        fetch the models now, to work offline later

The first picture with a model downloads it. After that no network is needed.
Add --help after a command for its options.
"""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(HELP)
        return 0
    if argv[0] == "--version":
        print(__version__)
        return 0
    if argv[0] not in COMMANDS:  # imagegen "a red fox"
        argv.insert(0, "make")
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except ImagegenError as e:
        print(f"\n{e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, Cancelled):
        print("\nStopped. Finished pictures are kept.", file=sys.stderr)
        return 130


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="imagegen")
    commands = parser.add_subparsers(required=True)

    def command(name: str, run, about: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=about, description=about)
        sub.set_defaults(run=run)
        return sub

    def picture_options(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--shape", choices=list(prompts.SHAPES), help="picture shape")
        sub.add_argument("--size", type=int, metavar="PIXELS", help="long side; default about 1 megapixel in all")
        sub.add_argument("--precision", choices=LEVELS, help="override the precision picked for this machine")
        sub.add_argument("-o", "--output", type=Path, default=Path("output"), help="folder (default: output)")

    make = command("make", _make, "Make pictures from one prompt.")
    make.add_argument("prompt", nargs="+")
    make.add_argument("-m", "--model", default=catalog.DEFAULT, help=f"{', '.join(catalog.MODELS)}")
    make.add_argument("-n", "--count", type=int, default=1, help="how many tries")
    make.add_argument("--seed", type=int, help="repeat an earlier picture; default is random")
    make.add_argument("--open", action="store_true", help="open the pictures when done")
    picture_options(make)

    batch = command("batch", _batch, "Make every picture in a JSON file. A re-run makes only what changed.")
    batch.add_argument("file", type=Path)
    batch.add_argument("-m", "--models", default=catalog.DEFAULT, help="one, several (z-image,klein) or all")
    batch.add_argument("--seed", type=int, default=42, help="for entries without their own (default: 42)")
    batch.add_argument("--overwrite", action="store_true", help="make pictures again even when nothing changed")
    picture_options(batch)

    ui = command("ui", _ui, "Open the studio in your browser. Only this machine can reach it.")
    ui.add_argument("--port", type=int, default=7860)
    ui.add_argument("--no-browser", action="store_true", help="don't open a browser window")
    ui.add_argument("-o", "--output", type=Path, default=Path("output"))

    models = command("models", _models, "Show the models and what fits this machine.")
    models.add_argument("--ram", type=int, metavar="GB", help="show the choice for another machine")

    download = command("download", _download, "Fetch models now, or check them for updates.")
    download.add_argument("models", nargs="?", default=catalog.DEFAULT, help="one, several or all")
    download.add_argument("--precision", choices=LEVELS)
    return parser


def _make(args: argparse.Namespace) -> int:
    model = catalog.get(args.model)
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        raise ImagegenError("Write what you want to see, in quotes.")
    if not 1 <= args.count <= 100:
        raise ImagegenError("--count goes from 1 to 100.")
    first = random.randrange(2**31) if args.seed is None else args.seed
    if not 0 <= first < 2**32 - args.count:
        raise ImagegenError("--seed must be a whole number from 0 to 4294967195.")
    width, height = prompts.dimensions(args.shape or "square", args.size)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = prompts.safe_name(prompt, 40)
    jobs = [prompts.Job(f"{stamp}-{name}-{s}", prompt, width, height, s) for s in range(first, first + args.count)]
    studio = _studio()
    _agree(studio, [model], args.precision)
    pictures = studio.run([model], jobs, lambda m, j: args.output / f"{j.name}.png", args.precision)
    if args.open:
        _open([p.path for p in pictures if p.status != "failed"])
    return _summary(pictures)


def _batch(args: argparse.Namespace) -> int:
    if not 0 <= args.seed < 2**32:
        raise ImagegenError("--seed must be a whole number from 0 to 4294967295.")
    models = catalog.parse(args.models)
    jobs = prompts.load(args.file, args.seed, args.shape, args.size)
    studio = _studio()
    if args.models.strip() == "all":
        models = _that_run_here(models, studio.machine, args.precision)
    _agree(studio, models, args.precision)
    print(f"{len(jobs)} prompt{'s' * (len(jobs) > 1)}, {len(models)} model{'s' * (len(models) > 1)}")
    pictures = studio.run(
        models, jobs, lambda m, j: args.output / m.key / f"{j.name}.png", args.precision, args.overwrite
    )
    if len(models) > 1:
        print(f"\nSide by side: {compare_page(pictures, jobs, models, args.output)}")
    return _summary(pictures)


def _that_run_here(models: list[Model], machine: hardware.Machine, precision: str | None) -> list[Model]:
    """'all' means all that this machine can run; a model named by hand still fails loudly."""
    kept = []
    for model in models:
        try:
            catalog.choose(model, machine.ram_gb, machine.engine, precision)
            kept.append(model)
        except ImagegenError as e:
            print(f"Leaving out {model.name}: {e}")
    if not kept:
        raise ImagegenError("No model fits this machine.")
    return kept


def _ui(args: argparse.Namespace) -> int:
    from imagegen.web import serve

    return serve(hardware.detect(), args.output, args.port, open_browser=not args.no_browser)


def _models(args: argparse.Namespace) -> int:
    here = hardware.detect()
    if args.ram is not None:
        here = hardware.Machine(args.ram, "mflux")
        print(f"A Mac with {args.ram} GB of memory:\n")
    else:
        kind = "Apple Silicon" if here.engine == "mflux" else "NVIDIA or CPU"
        print(f"This machine: {here.ram_gb} GB of memory, {kind}\n")
    print(f"{'':2}{'NAME':9}{'MODEL':23}{'PRECISION':11}{'DOWNLOAD':10}{'ON DISK':9}{'LICENCE':20}GOOD FOR")
    for model in catalog.MODELS.values():
        mark = "*" if model.key == catalog.DEFAULT else ""
        try:
            level, source = catalog.choose(model, here.ram_gb, here.engine)
            size, ready = f"{source.download_gb:g} GB", "yes" if weights.local(source) else "no"
        except ImagegenError:
            level, size, ready = "too large", "", ""
            if model.hub is None and here.engine != "mflux":
                level = "Mac only"
        about = f"{model.licence:20}{model.good_for}"
        print(f"{mark:2}{model.key:9}{model.name:23}{level:11}{size:10}{ready:9}{about}")
    print("\n* used when you don't name one with -m")
    return 0


def _download(args: argparse.Namespace) -> int:
    machine = hardware.detect()
    models = catalog.parse(args.models)
    if args.models.strip() == "all":
        models = _that_run_here(models, machine, args.precision)
    studio = _studio()
    _agree(studio, models, args.precision)
    for model in models:
        level, source = catalog.choose(model, machine.ram_gb, machine.engine, args.precision)
        print(f"{model.name}, {level}, {source.download_gb:g} GB")
        folder = prepare(model, source, machine.engine, studio.events, refresh=True)
        print(f"Ready: {folder}")
    return 0


def _agree(studio: Studio, models: list[Model], precision: str | None) -> None:
    """Show a restricted licence before its first download, and go on only with a typed yes."""
    for model in models:
        if not model.restricted:
            continue
        _, source = catalog.choose(model, studio.machine.ram_gb, studio.machine.engine, precision)
        if weights.local(source):
            continue
        print(f"{model.terms}\nFull terms: {model.terms_url}")
        if not sys.stdin.isatty():
            raise ImagegenError(f"Run 'imagegen download {model.key}' in a terminal to agree to these terms.")
        if input("Have you read the terms, and do you agree? Type yes: ").strip().lower() != "yes":
            raise ImagegenError(f"{model.name} was not downloaded.")
        studio.agreed.add(model.key)


def _studio() -> Studio:
    def on_model(model: Model, level: str, source: catalog.Weights, download: bool) -> None:
        print(f"\n{model.name} ({level})")
        if download:
            print(f"First use: downloading {source.download_gb:g} GB. This happens once.")

    def on_done(p: Picture) -> None:
        if p.status == "made":
            print(f"  {p.path}  {p.seconds:.0f} s")
        elif p.status == "kept":
            print(f"  {p.path}  already made")
        else:
            print(f"  {p.job.name} failed: {p.error}", file=sys.stderr)

    return Studio(
        hardware.detect(),
        Events(
            model=on_model,
            shrinking=lambda model, source: print(
                f"Saving a smaller copy, {source.kept_gb:g} GB. This happens once.", flush=True
            ),
            loading=lambda model: print("Loading..."),
            start=lambda model, job, number, count: print(
                f"[{number}/{count}] {job.width}x{job.height}, seed {job.seed}: {job.prompt[:70]}", flush=True
            ),
            done=on_done,
        ),
    )


def _summary(pictures: list[Picture]) -> int:
    count = {status: sum(p.status == status for p in pictures) for status in ("made", "kept", "failed")}
    parts = [f"{count['made']} made"]
    parts += [f"{count[s]} {w}" for s, w in (("kept", "unchanged"), ("failed", "failed")) if count[s]]
    print(f"\n{', '.join(parts)}.")
    return 1 if count["failed"] else 0


def _open(paths: list[Path]) -> None:
    for path in paths:
        if sys.platform == "win32":
            os.startfile(path)
        else:
            subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(path)], check=False)
