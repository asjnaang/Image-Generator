"""Only safetensors weights, on Linux and Windows. The libraries are stand-ins, so this needs no download."""

import sys
from types import ModuleType

import pytest

from imagegen import catalog, engines, weights
from imagegen.catalog import Weights
from imagegen.errors import ImagegenError

MODEL = catalog.get("z-image")


@pytest.fixture
def pipeline(monkeypatch):
    class DiffusionPipeline:
        asked = []
        error = None

        @classmethod
        def download(cls, repo, **options):
            return cls.answer(options)

        @classmethod
        def from_pretrained(cls, folder, **options):
            return cls.answer(options)

        @classmethod
        def answer(cls, options):
            cls.asked.append(options.get("use_safetensors"))
            if cls.error:
                raise cls.error
            return "ready"

    diffusers, torch = ModuleType("diffusers"), ModuleType("torch")
    diffusers.DiffusionPipeline = DiffusionPipeline
    torch.bfloat16 = "bfloat16"
    torch.cuda = ModuleType("torch.cuda")
    torch.cuda.is_available = lambda: False
    monkeypatch.setitem(sys.modules, "diffusers", diffusers)
    monkeypatch.setitem(sys.modules, "torch", torch)
    return DiffusionPipeline


def download():
    return weights._fetch(MODEL.hub, "diffusers")


def load():
    return engines.DiffusersEngine(MODEL, "folder")


@pytest.mark.parametrize("act", [download, load])
def test_only_safetensors_is_asked_for(pipeline, act):
    act()
    assert pipeline.asked == [True]


@pytest.mark.parametrize(
    ("act", "words"),
    [
        (download, "Could not find the necessary `safetensors` weights in ['unet/model.bin'] (variant=None)"),
        (load, "Error no file named diffusion_pytorch_model.safetensors found in directory folder."),
    ],
)
def test_model_without_safetensors_is_explained(pipeline, act, words):
    pipeline.error = OSError(words)
    with pytest.raises(ImagegenError, match="the only one this tool loads"):
        act()


def test_the_command_shows_that_explanation(pipeline, monkeypatch, tmp_path):
    monkeypatch.setattr("huggingface_hub.constants.HF_HUB_CACHE", str(tmp_path))
    pipeline.error = OSError("Could not find the necessary `safetensors` weights in [] (variant=None)")
    with pytest.raises(ImagegenError, match="the only one this tool loads"):
        weights.ensure(Weights("org/model", 0.001, 1), "Model", "diffusers")


def test_the_folder_to_delete_holds_the_files_themselves(pipeline):
    """The folder that the library loads from holds only links, so deleting that one would repair nothing."""
    pipeline.error = OSError("Error no file named model.safetensors found in directory folder.")
    with pytest.raises(ImagegenError, match="models--Tongyi-MAI--Z-Image-Turbo$") as told:
        load()
    assert "Hugging Face cache, which other tools may use" in str(told.value)


@pytest.mark.parametrize(
    "words",
    [
        "Unable to load weights from checkpoint file for 'a.safetensors' at 'a.safetensors'. ",
        "folder does not appear to have a file named a-1.safetensors which is required according to the index.",
    ],
)
def test_damaged_files_are_not_called_the_wrong_format(pipeline, words):
    pipeline.error = OSError(words)
    with pytest.raises(OSError, match="a(-1)?.safetensors"):
        load()


def test_real_library_refuses_other_formats(tmp_path, monkeypatch):
    """The stand-ins above repeat the library's words; this one notices when the words or the behaviour change."""
    pytest.importorskip("torch")
    diffusers = pytest.importorskip("diffusers")
    from diffusers.pipelines.pipeline_loading_utils import _get_ignore_patterns

    unet = diffusers.UNet2DModel(
        sample_size=8, block_out_channels=(4,), layers_per_block=1, norm_num_groups=2, attention_head_dim=2,
        down_block_types=("DownBlock2D",), up_block_types=("UpBlock2D",),
    )  # fmt: skip
    pipe = diffusers.DDPMPipeline(unet, diffusers.DDPMScheduler())
    pipe.save_pretrained(tmp_path / "safe")
    pipe.save_pretrained(tmp_path / "other", safe_serialization=False)
    engines.DiffusersEngine(MODEL, tmp_path / "safe")
    with pytest.raises(ImagegenError, match="the only one this tool loads"):
        engines.DiffusersEngine(MODEL, tmp_path / "other")

    def download(repo, use_safetensors=None):
        _get_ignore_patterns([], ["unet"], ["unet/diffusion_pytorch_model.bin"], bool(use_safetensors),
                             not use_safetensors, False, False, False)  # fmt: skip

    monkeypatch.setattr(diffusers.DiffusionPipeline, "download", download)
    with pytest.raises(ImagegenError, match="the only one this tool loads"):
        weights._fetch(MODEL.hub, "diffusers")


@pytest.mark.parametrize("act", [download, load])
def test_other_errors_keep_their_own_words(pipeline, act):
    pipeline.error = PermissionError(13, "Permission denied", "model.safetensors")
    with pytest.raises(PermissionError):
        act()
