import shutil
import signal
from collections import namedtuple

import httpx
import huggingface_hub
import pytest
from huggingface_hub.errors import IncompleteSnapshotError, LocalEntryNotFoundError

from imagegen import catalog, engines, weights
from imagegen.catalog import Weights
from imagegen.errors import ImagegenError
from imagegen.runner import Events, prepare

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
            if snapshot.exists() and hub_state.leaves_files_out:
                raise IncompleteSnapshotError("1 file(s) are missing (assets/sample.png)", str(snapshot))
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
        leaves_files_out = False  # as diffusers does with files that no picture needs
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


def test_download_without_the_files_nobody_needs_is_a_finished_one(hub):
    hub.leaves_files_out = True
    folder = weights.ensure(SOURCE, "Model", "mflux")
    hub.offline = True
    assert weights.local(SOURCE) == folder
    assert weights.ensure(SOURCE, "Model", "mflux") == folder
    assert len(hub.calls) == 1


def test_that_download_is_still_checked(hub):
    hub.leaves_files_out = hub.offline = True
    with pytest.raises(ImagegenError):
        weights.ensure(SOURCE, "Model", "mflux")
    assert weights.local(SOURCE) is None  # interrupted
    hub.offline = False
    folder = weights.ensure(SOURCE, "Model", "mflux")
    (folder / "two").unlink()
    assert weights.local(SOURCE) is None  # a file was deleted
    (folder / weights.DONE).write_text("")
    assert weights.local(SOURCE) is None  # a note from an older version, without the list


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


BIG = Weights("org/model", 1.0, 16, kept_as="small-q8", kept_gb=0.4, shrink_options={"quantize": 8})
MODEL = catalog.get("ming")


@pytest.fixture
def shrink(hub, monkeypatch):
    """Stands in for the engine that writes the smaller weights."""

    def save(model, source, original, to):
        assert (original / "one").exists() and (original / "two").exists()
        (to / "small").write_bytes(b"y" * 100)
        if save.error:
            raise save.error
        save.count += 1

    save.count, save.error = 0, None
    monkeypatch.setattr(engines, "save_smaller", save)
    return save


def ready():
    return prepare(MODEL, BIG, "mflux", Events())


def test_smaller_copy_takes_the_place_of_the_download(hub, shrink):
    folder = ready()
    assert (folder / "small").is_file()
    assert not hub.repo.exists()
    assert weights.local(BIG) == folder
    assert ready() == prepare(MODEL, BIG, "mflux", Events(), refresh=True) == folder
    assert (shrink.count, len(hub.calls)) == (1, 1)  # neither a load nor `imagegen download` starts over


@pytest.mark.parametrize("error", [KeyboardInterrupt, RuntimeError])
def test_stopped_save_keeps_the_download_and_starts_the_copy_again(hub, shrink, error):
    shrink.error = error()
    with pytest.raises(error):
        ready()
    assert weights.kept(BIG) is None
    assert weights.local(BIG) == hub.repo / "snapshots" / "abc"
    shrink.error = None
    assert ready() == weights.kept(BIG)
    assert len(hub.calls) == 1


def test_killed_save_is_not_taken_for_a_finished_one(hub, shrink):
    left = hub.repo.parent / "models--imagegen--small-q8" / "snapshots" / "1.part"
    left.mkdir(parents=True)
    (left / "half").touch()
    assert weights.local(BIG) is None
    folder = ready()
    assert sorted(p.name for p in folder.iterdir()) == [weights.DONE, "small"]
    assert not left.exists()


def test_original_from_another_tool_is_used_but_not_deleted(hub, shrink):
    huggingface_hub.snapshot_download("org/model")
    ready()
    ready()
    assert (hub.repo / "snapshots" / "abc" / "one").exists()


def test_original_is_deleted_later_if_the_run_was_cut_off_before_that(hub, shrink, monkeypatch):
    with monkeypatch.context() as cut_off:
        cut_off.setattr(weights, "drop_original", lambda source: None)
        ready()
    assert hub.repo.exists()
    ready()
    assert not hub.repo.exists()


def test_original_is_deleted_through_a_linked_cache_but_not_what_others_share(hub, shrink, tmp_path, monkeypatch):
    link = tmp_path.with_name(tmp_path.name + "-link")
    link.symlink_to(tmp_path)
    monkeypatch.setattr("huggingface_hub.constants.HF_HUB_CACHE", str(link))
    other = tmp_path / "models--org--other" / "snapshots" / "def"
    other.mkdir(parents=True)
    (other / "file").write_bytes(b"z")
    ready()
    assert not hub.repo.exists()
    assert (other / "file").exists()


def test_library_sees_the_smaller_copy_as_a_download(hub, shrink):
    ready()
    found = huggingface_hub.scan_cache_dir(hub.repo.parent)
    assert [r.repo_id for r in found.repos] == ["imagegen/small-q8"]
    assert [r.refs for repo in found.repos for r in repo.revisions] == [frozenset({"main"})]


def test_room_is_checked_for_both_copies(hub, shrink, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(0, 0, int(3.2e9)))
    with pytest.raises(ImagegenError, match="needs 1 GB more on the disk and 3 GB is free"):
        ready()  # 1.0 to download, 0.4 for the copy, and 2 to spare
    assert hub.calls == []
    huggingface_hub.snapshot_download("org/model")
    (hub.repo / "snapshots" / "abc" / weights.DONE).touch()
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(0, 0, int(2.1e9)))
    with pytest.raises(ImagegenError, match="for its smaller copy"):
        ready()
    assert shrink.count == 0
