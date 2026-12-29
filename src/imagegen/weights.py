"""Model weights: on disk, downloading, and enough room for them."""

from __future__ import annotations

import os
import shutil
import signal
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from imagegen.catalog import Weights
from imagegen.errors import ImagegenError

GB = 1000**3
# Written into the downloaded folder once every file has arrived. The Hugging Face cache makes that folder at the
# first file, so the folder alone doesn't show that a download finished. Deleting the weights deletes the note too.
# It lists the files that arrived.
DONE = ".imagegen-complete"
# Written next to a download that this tool started. Only those originals are deleted once a smaller copy is kept;
# any other was put there for another tool.
OURS = ".imagegen-download"


def hub_folder(repo: str) -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE) / f"models--{repo.replace('/', '--')}"


def kept(weights: Weights) -> Path | None:
    """The smaller copy, when these weights have one and it is whole."""
    folder = _kept_folder(weights)
    return folder if weights.kept_as and (folder / DONE).is_file() else None


def _kept_folder(weights: Weights) -> Path:
    # Laid out like a download, so that `hf cache` lists and deletes it like one
    return hub_folder(f"imagegen/{weights.kept_as}") / "snapshots" / "1"


def local(weights: Weights) -> Path | None:
    """What is ready to use without the network: the smaller copy, the finished download, or None."""
    if folder := kept(weights):
        return folder
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import IncompleteSnapshotError, LocalEntryNotFoundError

    try:
        folder = Path(snapshot_download(weights.repo, local_files_only=True, ignore_patterns=[*weights.skip]))
    except IncompleteSnapshotError as e:
        # diffusers fetches only the files that it needs, so the library misses the others. Ask our own note instead.
        folder = Path(e.snapshot_path)
        return folder if _all_noted_files(folder) else None
    except LocalEntryNotFoundError:
        return None
    if not (folder / DONE).is_file():
        return None
    # A file deleted from the cache leaves a dangling link behind
    return folder if all(p.exists() for p in folder.rglob("*")) else None


def _all_noted_files(folder: Path) -> bool:
    note = folder / DONE
    names = note.read_text(encoding="utf-8").splitlines() if note.is_file() else []
    return bool(names) and all((folder / name).exists() for name in names)  # older notes are empty: check online once


def downloaded_bytes(repo: str) -> int:
    total = 0
    for file in (hub_folder(repo) / "blobs").glob("*"):
        try:
            total += file.stat().st_blocks * 512 if hasattr(os, "statvfs") else file.stat().st_size
        except FileNotFoundError:  # renamed when it finished
            continue
    return total


def ensure(weights: Weights, name: str, engine: str, refresh: bool = False) -> Path:
    """The folder with the weights, downloading or resuming when needed."""
    folder = kept(weights) or (None if refresh else local(weights))
    if folder:
        return folder
    _check_room(weights, name)
    repo = hub_folder(weights.repo)
    if weights.kept_as and not repo.exists():
        repo.mkdir(parents=True)
        (repo / OURS).touch()
    from httpx import HTTPError  # what a dropped connection raises
    from huggingface_hub.errors import GatedRepoError, HfHubHTTPError, LocalEntryNotFoundError

    try:
        with _ctrl_c_stops_it():
            folder = Path(_fetch(weights, engine))
    except GatedRepoError:
        raise ImagegenError(
            f"{name} asks you to accept its terms first. Open https://huggingface.co/{weights.repo}, accept them "
            "there, then run: uv run hf auth login"
        ) from None
    except (LocalEntryNotFoundError, HfHubHTTPError, HTTPError, OSError) as e:
        reason = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        raise ImagegenError(
            f"The download of {name} stopped: {reason}\nRun the same command again; the files that arrived are kept."
        ) from None
    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and p.name != DONE)
    (folder / DONE).write_text("\n".join(names), encoding="utf-8")
    return folder


def keep_smaller(weights: Weights, name: str, save: Callable[[Path], None]) -> Path:
    """Have `save` write the smaller copy, then delete the original if this tool downloaded it."""
    folder = _kept_folder(weights)
    part = folder.with_name("1.part")
    if part.exists():  # an earlier try was stopped
        shutil.rmtree(part)
    free = shutil.disk_usage(_on_disk(folder)).free / GB
    if weights.kept_gb + 2 > free:
        raise ImagegenError(
            f"{name} needs {weights.kept_gb:.0f} GB more on the disk for its smaller copy and {free:.0f} GB is free."
        )
    part.mkdir(parents=True)
    try:
        save(part)
        (part / DONE).touch()
        refs = folder.parent.parent / "refs"
        refs.mkdir(exist_ok=True)
        (refs / "main").write_text(folder.name)  # without it, `hf cache prune` would take the copy for a leftover
        if folder.exists():  # damaged: it had no DONE note
            shutil.rmtree(folder)
        part.rename(folder)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    drop_original(weights)
    return folder


def drop_original(weights: Weights) -> None:
    """Delete the original behind a smaller copy, but only one that this tool downloaded."""
    repo = hub_folder(weights.repo).resolve()  # the cache folder can be a link, and the library follows it
    if not kept(weights) or not (repo / OURS).is_file():
        return
    from huggingface_hub import scan_cache_dir

    # The library's own delete, because the cache can share one file between several models
    cache = scan_cache_dir(repo.parent)
    revisions = [r.commit_hash for found in cache.repos if found.repo_path == repo for r in found.revisions]
    cache.delete_revisions(*revisions).execute()


def _on_disk(folder: Path) -> Path:
    return next(p for p in (folder, *folder.parents) if p.exists())


def abort() -> None:
    """Cut off a running download. The library would first finish every file it has started, gigabytes later."""
    from huggingface_hub.utils._xet import abort_xet_session

    abort_xet_session()


@contextmanager
def _ctrl_c_stops_it() -> Iterator[None]:
    if threading.current_thread() is not threading.main_thread():  # only the main thread hears Ctrl+C
        yield
        return

    def stop(signum, frame) -> None:
        abort()
        raise KeyboardInterrupt

    before = signal.signal(signal.SIGINT, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def _fetch(weights: Weights, engine: str) -> str:
    if engine == "mflux":
        from huggingface_hub import snapshot_download

        return snapshot_download(weights.repo, ignore_patterns=[*weights.skip])
    from diffusers import DiffusionPipeline  # skips files in the repo that the pipeline doesn't use

    try:
        return DiffusionPipeline.download(weights.repo, use_safetensors=True)
    except OSError as e:
        # Other errors can name a .safetensors file too, so only the library's own words for this one count
        if "Could not find the necessary `safetensors` weights" not in str(e):
            raise
        raise ImagegenError(
            f"{weights.repo} has no weights in the safetensors format, the only one this tool loads."
        ) from None


def _check_room(weights: Weights, name: str) -> None:
    disk = _on_disk(hub_folder(weights.repo))
    missing = weights.download_gb - downloaded_bytes(weights.repo) / GB + weights.kept_gb
    free = shutil.disk_usage(disk).free / GB
    if missing + 2 > free:
        raise ImagegenError(
            f"{name} needs {missing:.0f} GB more on the disk and {free:.0f} GB is free. Free some space, or set "
            "HF_HOME to a folder on a larger disk."
        )
