import shutil
import signal
from collections import namedtuple

import httpx
import huggingface_hub
import pytest
from huggingface_hub.errors import LocalEntryNotFoundError

from imagegen import weights
from imagegen.catalog import Weights
from imagegen.errors import ImagegenError

SOURCE = Weights("org/model", 1.0, 16)


@pytest.fixture
def hub(tmp_path, monkeypatch):
    """A Hugging Face cache in a temporary folder, with the network replaced by a function."""
    monkeypatch.setattr("huggingface_hub.constants.HF_HUB_CACHE", str(tmp_path))
    repo = tmp_path / "models--org--model"
    snapshot = repo / "snapshots" / "abc"
    calls = []

    def file(name):
        blob = repo / "blobs" / name
        blob.parent.mkdir(parents=True, exist_ok=True)
        blob.write_bytes(b"x" * 5000)
        snapshot.mkdir(parents=True, exist_ok=True)
        (snapshot / name).symlink_to(blob)

    def download(repo_id, local_files_only=False, **_):
        if local_files_only:
            if snapshot.exists():
                return str(snapshot)
            raise LocalEntryNotFoundError("none")
        calls.append(repo_id)
        if not (snapshot / "one").exists():
            file("one")
        if hub_state.offline:
            raise hub_state.error("no network")
        if not (snapshot / "two").exists():
            file("two")
        return str(snapshot)

    class hub_state:
        offline = False
        error = LocalEntryNotFoundError

    hub_state.calls, hub_state.repo = calls, repo
    monkeypatch.setattr(huggingface_hub, "snapshot_download", download)
    return hub_state


@pytest.mark.parametrize("error", [LocalEntryNotFoundError, httpx.RemoteProtocolError, httpx.ConnectError, OSError])
def test_interrupted_download_is_not_taken_for_a_finished_one(hub, error):
    hub.offline, hub.error = True, error
    with pytest.raises(ImagegenError, match="files that arrived are kept"):
        weights.ensure(SOURCE, "Model", "mflux")
    assert weights.local(SOURCE) is None  # half the files are there
    hub.offline = False
    folder = weights.ensure(SOURCE, "Model", "mflux")
    assert weights.local(SOURCE) == folder
    assert len(hub.calls) == 2


def test_finished_download_needs_no_network(hub):
    weights.ensure(SOURCE, "Model", "mflux")
    hub.offline = True
    weights.ensure(SOURCE, "Model", "mflux")
    assert len(hub.calls) == 1


def test_deleted_file_is_noticed(hub):
    weights.ensure(SOURCE, "Model", "mflux")
    (hub.repo / "blobs" / "two").unlink()
    assert weights.local(SOURCE) is None


def test_full_disk_is_refused_before_downloading(hub, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(0, 0, int(2.5e9)))
    with pytest.raises(ImagegenError, match="needs 1 GB more on the disk and 2 GB is free"):
        weights.ensure(SOURCE, "Model", "mflux")
    assert hub.calls == []


def test_ctrl_c_cuts_a_download_off(hub, monkeypatch):
    """Without the cut, the library finishes the files it has started, which can take many minutes."""
    cut = []
    monkeypatch.setattr("huggingface_hub.utils._xet.abort_xet_session", lambda: cut.append(1))
    monkeypatch.setattr(weights, "_fetch", lambda repo, engine: signal.raise_signal(signal.SIGINT))
    before = signal.getsignal(signal.SIGINT)
    with pytest.raises(KeyboardInterrupt):
        weights.ensure(SOURCE, "Model", "mflux")
    assert cut == [1]
    assert signal.getsignal(signal.SIGINT) is before
    assert weights.local(SOURCE) is None
