"""The calls this project makes, checked against the engine that is really installed."""

import importlib
import inspect

import pytest

from imagegen.catalog import LEVELS, MODELS

BITS = {"q4": 4, "q6": 6, "q8": 8, "bf16": 16}


@pytest.mark.parametrize("model", MODELS.values(), ids=MODELS)
def test_mflux(model):
    config = pytest.importorskip("mflux.models.common.config").ModelConfig
    module, name = model.mflux_class.split(":")
    cls = getattr(importlib.import_module(module), name)
    assert getattr(config, model.mflux_config)().model_name
    inspect.signature(cls.__init__).bind(None, model_config=1, model_path="x", **model.mflux_options)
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
