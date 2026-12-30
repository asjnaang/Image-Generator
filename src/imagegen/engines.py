"""The two engines. Each loads one model and draws one picture at a time.

An engine must be made and used on the same thread: MLX ties its work to the thread that started it.
"""

from __future__ import annotations

import gc
import importlib
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from imagegen import hardware, weights
from imagegen.catalog import Model, Weights
from imagegen.errors import Cancelled, ImagegenError

if TYPE_CHECKING:
    from PIL.Image import Image

# Called after each step with (step, steps). Raising stops the picture.
OnStep = Callable[[int, int], None]


class Engine(Protocol):
    def generate(self, prompt: str, width: int, height: int, seed: int, on_step: OnStep) -> Image: ...

    def close(self) -> None: ...


def create(engine: str, model: Model, folder: Path) -> Engine:
    if engine == "mflux":
        return MfluxEngine(model, folder, mflux_options(model))
    return DiffusersEngine(model, folder)


def save_smaller(model: Model, source: Weights, original: Path, to: Path) -> None:
    """Write the smaller weights that `source` asks for. mflux reads their precision back from the files."""
    engine = MfluxEngine(model, original, {**model.mflux_options, **source.shrink_options})
    try:
        engine.save(to)
    finally:
        engine.close()


def mflux_options(model: Model) -> dict[str, object]:
    options = dict(model.mflux_options)
    if model.half_precision and hardware.chip().startswith(("Apple M1", "Apple M2")):
        import mlx.core as mx

        options["compute_precision"] = mx.float16
    return options


class MfluxEngine:
    """Apple Silicon, through mflux and MLX."""

    def __init__(self, model: Model, folder: Path, options: dict[str, object]):
        import mlx.core as mx
        from mflux.models.common.config import ModelConfig

        # MLX keeps freed memory for reuse, without limit by default. That took 7 GB more and made the machine swap.
        mx.set_cache_limit(10**9)
        module, name = model.mflux_class.split(":")
        self._model = getattr(importlib.import_module(module), name)(
            model_config=getattr(ModelConfig, model.mflux_config)(),
            model_path=str(folder),
            **options,
        )
        self._steps = model.steps
        self._on_step: OnStep = lambda step, steps: None
        self._model.callbacks.register(self)

    def call_in_loop(self, t, seed, prompt, latents, config, time_steps) -> None:  # mflux callback
        self._on_step(t + 1, config.num_inference_steps)

    def generate(self, prompt: str, width: int, height: int, seed: int, on_step: OnStep) -> Image:
        from mflux.utils.exceptions import StopImageGenerationException  # what mflux makes of Ctrl+C

        self._on_step = on_step
        try:
            result = self._model.generate_image(
                seed=seed, prompt=prompt, num_inference_steps=self._steps, width=width, height=height
            )
        except StopImageGenerationException:
            raise Cancelled from None
        return flatten(result.image)

    def save(self, folder: Path) -> None:
        self._model.save_model(str(folder))

    def close(self) -> None:
        import mlx.core as mx

        self._model = None
        gc.collect()
        mx.clear_cache()


class DiffusersEngine:
    """NVIDIA cards, or the CPU, through diffusers and PyTorch."""

    def __init__(self, model: Model, folder: Path):
        import torch
        from diffusers import DiffusionPipeline

        self._torch = torch
        try:
            self._pipe = DiffusionPipeline.from_pretrained(
                folder, dtype=torch.bfloat16, local_files_only=True, use_safetensors=True
            )
        except OSError as e:
            # What both libraries say when a part has no such file. A damaged one gives other words, which are kept.
            if not (str(e).startswith("Error no file named") and "safetensors" in str(e)):
                raise
            raise ImagegenError(
                f"The files of {model.name} on this computer are not all in the safetensors format, the only one this "
                f"tool loads. They are in the Hugging Face cache, which other tools may use too. If none of them needs "
                f"this model, delete its folder and download again: {weights.hub_folder(model.hub.repo)}"
            ) from None
        if torch.cuda.is_available():
            # Keeps only the part that is working on the card, so models larger than its memory still run
            self._pipe.enable_model_cpu_offload()
        self._steps, self._options = model.steps, model.hub_options

    def generate(self, prompt: str, width: int, height: int, seed: int, on_step: OnStep) -> Image:
        def callback(pipe, step, timestep, tensors):
            on_step(step + 1, self._steps)
            return tensors

        return self._pipe(
            prompt=prompt,
            width=width,
            height=height,
            num_inference_steps=self._steps,
            generator=self._torch.Generator("cpu").manual_seed(seed),
            callback_on_step_end=callback,
            **self._options,
        ).images[0]

    def close(self) -> None:
        self._pipe = None
        gc.collect()
        if self._torch.cuda.is_available():
            self._torch.cuda.empty_cache()


def flatten(image: Image) -> Image:
    """Ming-Image draws on a transparent canvas; put it on white like every other model."""
    if image.mode != "RGBA":
        return image
    from PIL import Image as Pil

    canvas = Pil.new("RGB", image.size, "white")
    canvas.paste(image, mask=image.getchannel("A"))
    return canvas
