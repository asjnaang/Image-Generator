"""The calls this project makes, checked against the engine that is really installed."""

import importlib
import inspect

import pytest

from imagegen import hardware
from imagegen.catalog import LEVELS, MODELS
from imagegen.engines import MfluxEngine, mflux_options
from imagegen.errors import Cancelled

BITS = {"q4": 4, "q6": 6, "q8": 8, "bf16": 16}


@pytest.mark.parametrize("model", MODELS.values(), ids=MODELS)
def test_mflux(model):
    config = pytest.importorskip("mflux.models.common.config").ModelConfig
    module, name = model.mflux_class.split(":")
    cls = getattr(importlib.import_module(module), name)
    assert getattr(config, model.mflux_config)().model_name
    for source in model.weights.values():
        options = {**model.mflux_options, **source.shrink_options}
        inspect.signature(cls.__init__).bind(None, model_config=1, model_path="x", **options)
        assert bool(source.kept_as) == bool(source.shrink_options) == bool(source.kept_gb)
        if source.kept_as:
            inspect.signature(cls.save_model).bind(None, "x")
    inspect.signature(cls.generate_image).bind(None, seed=1, prompt="x", num_inference_steps=1, width=1, height=1)


def test_mflux_tiers_and_weight_names_agree():
    resolution = pytest.importorskip("mflux.models.common.resolution.prequantized_resolution")
    from mflux.models.common.config import ModelConfig

    prequantized = resolution.PrequantizedResolution
    for ram, level in ((16, "q4"), (24, "q6"), (36, "q8"), (64, "bf16")):
        bits, _ = prequantized.auto_level(ModelConfig.z_image_turbo(), ram * 2**30)
        assert bits == BITS[level] and level in LEVELS
    for model in MODELS.values():
        stem = getattr(ModelConfig, model.mflux_config)().mflux_repo_stem
        if stem:  # Ming-Image is published but not yet named in mflux's own table
            for level, source in model.weights.items():
                assert source.repo == prequantized.repo_id(stem, BITS[level])


@pytest.mark.parametrize(("chip", "half"), [("Apple M1 Max", True), ("Apple M2", True), ("Apple M4 Pro", False)])
def test_half_precision_only_where_it_is_faster(monkeypatch, chip, half):
    """M1 and M2 have no hardware for bf16, the number format of these models."""
    mx = pytest.importorskip("mlx.core")
    monkeypatch.setattr(hardware, "chip", lambda: chip)
    for model in MODELS.values():
        cls = getattr(importlib.import_module(model.mflux_class.split(":")[0]), model.mflux_class.split(":")[1])
        offered = "compute_precision" in inspect.signature(cls.__init__).parameters
        assert offered or not model.half_precision
        extra = {"compute_precision": mx.float16} if half and model.half_precision else {}
        assert mflux_options(model) == {**model.mflux_options, **extra}


def test_ctrl_c_in_mflux_stops_the_run():
    """mflux turns Ctrl+C into an error of its own, which must not count as one failed picture in a batch."""
    stopped = pytest.importorskip("mflux.utils.exceptions").StopImageGenerationException

    class Interrupted:
        def generate_image(self, **options):
            raise stopped("Stopping image generation at step 1/4")

    engine = MfluxEngine.__new__(MfluxEngine)
    engine._model, engine._steps = Interrupted(), 4
    with pytest.raises(Cancelled):
        engine.generate("a fox", 256, 256, 1, lambda step, steps: None)


@pytest.mark.parametrize(
    ("key", "pipeline"),
    [("z-image", "ZImagePipeline"), ("klein", "Flux2KleinPipeline"), ("ernie", "ErnieImagePipeline")],
)
def test_diffusers(key, pipeline):
    diffusers = pytest.importorskip("diffusers")
    pytest.importorskip("torch")
    inspect.signature(getattr(diffusers, pipeline).__call__).bind(
        None, prompt="x", width=1, height=1, num_inference_steps=1, generator=None, callback_on_step_end=None,
        **MODELS[key].hub_options,
    )  # fmt: skip
