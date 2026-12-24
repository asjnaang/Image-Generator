"""Model weights: on disk, downloading, and enough room for them."""

from __future__ import annotations

import os
import shutil
import signal
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from imagegen.catalog import Weights
from imagegen.errors import ImagegenError

GB = 1000**3
# Written into the downloaded folder once every file has arrived. The Hugging Face cache makes that folder at the
# first file, so the folder alone doesn't show that a download finished. Deleting the weights deletes the note too.
DONE = ".imagegen-complete"


def _hub_folder(repo: str) -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE) / f"models--{repo.replace('/', '--')}"


def local(weights: Weights) -> Path | None:
    """The finished download, without using the network, or None."""
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        folder = Path(snapshot_download(weights.repo, local_files_only=True, ignore_patterns=[*weights.skip]))
    except LocalEntryNotFoundError:
        return None
    if not (folder / DONE).is_file():
        return None
    # A file deleted from the cache leaves a dangling link behind
    return folder if all(p.exists() for p in folder.rglob("*")) else None


def downloaded_bytes(repo: str) -> int:
    total = 0
    for file in (_hub_folder(repo) / "blobs").glob("*"):
        try:
            total += file.stat().st_blocks * 512 if hasattr(os, "statvfs") else file.stat().st_size
        except FileNotFoundError:  # renamed when it finished
            continue
    return total


def ensure(weights: Weights, name: str, engine: str, refresh: bool = False) -> Path:
    """The folder with the weights, downloading or resuming when needed."""
    folder = None if refresh else local(weights)
    if folder:
        return folder
    _check_room(weights, name)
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
    (folder / DONE).touch()
    return folder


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

    return DiffusionPipeline.download(weights.repo)


def _check_room(weights: Weights, name: str) -> None:
    folder = _hub_folder(weights.repo)
    disk = next(p for p in (folder, *folder.parents) if p.exists())
    missing = weights.download_gb - downloaded_bytes(weights.repo) / GB
    free = shutil.disk_usage(disk).free / GB
    if missing + 2 > free:
        raise ImagegenError(
            f"{name} needs {missing:.0f} GB more on the disk and {free:.0f} GB is free. Free some space, or set "
            "HF_HOME to a folder on a larger disk."
        )
