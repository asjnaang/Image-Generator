"""The models, and which precision of each one fits a machine.

Sizes are download sizes in GB from the model pages, read 2026-12-22. `needs_gb` is the machine memory from which
a precision is offered; it follows mflux's own tiers (4-bit from 16 GB, 6-bit from 24, 8-bit from 36, full
precision, called bf16, from 64) and is stricter where a model is larger. Sources: docs/MODELS.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from imagegen.errors import ImagegenError

LEVELS = ("q4", "q6", "q8", "bf16")


@dataclass(frozen=True)
class Weights:
    repo: str
    download_gb: float
    needs_gb: int
    skip: tuple[str, ...] = ()  # files in the repo that no picture needs
    # For originals that only run after being made smaller: do that once, keep the result under this name and size,
    # and load it from then on. `shrink_options` are what mflux needs to make it.
    kept_as: str = ""
    kept_gb: float = 0
    shrink_options: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Model:
    key: str
    name: str
    good_for: str
    steps: int
    licence: str
    mflux_class: str  # "module:Class"
    mflux_config: str  # ModelConfig factory name
    weights: dict[str, Weights]  # Apple Silicon, by precision
    hub: Weights | None = None  # original weights for the PyTorch engine; None = Apple Silicon only
    hub_options: dict[str, object] = field(default_factory=dict)
    terms: str = ""  # set when the licence restricts use: shown, and agreed to, before a download
    terms_url: str = ""
    mflux_options: dict[str, object] = field(default_factory=dict)
    half_precision: bool = False  # mflux can run it in the format that M1 and M2 chips are faster at

    @property
    def restricted(self) -> bool:
        return bool(self.terms)


def _tiers(stem: str, sizes: dict[str, tuple[float, int]]) -> dict[str, Weights]:
    return {level: Weights(f"mflux-community/{stem}-mflux-{level}", *size) for level, size in sizes.items()}


MODELS: dict[str, Model] = {
    m.key: m
    for m in (
        Model(
            key="z-image",
            name="Z-Image Turbo",
            good_for="Balanced, the default: photos, scenes, comics, correct words",
            steps=9,
            licence="Apache-2.0",
            mflux_class="mflux.models.z_image:ZImageTurbo",
            mflux_config="z_image_turbo",
            weights=_tiers("z-image-turbo", {"q4": (5.9, 16), "q6": (8.4, 24), "q8": (11.0, 36), "bf16": (20.5, 64)}),
            hub=Weights("Tongyi-MAI/Z-Image-Turbo", 32.9, 32),
            hub_options={"guidance_scale": 0.0},
        ),
        Model(
            key="klein",
            name="FLUX.2 klein 4B",
            good_for="Draft: fastest, but misspells and miscounts",
            steps=4,
            licence="Apache-2.0",
            mflux_class="mflux.models.flux2.variants:Flux2Klein",
            mflux_config="flux2_klein_4b",
            half_precision=True,
            weights=_tiers("flux2-klein-4b", {"q4": (4.6, 16), "q6": (6.6, 24), "q8": (8.6, 36), "bf16": (16.0, 64)}),
            hub=Weights("black-forest-labs/FLUX.2-klein-4B", 16.0, 24),
            hub_options={"guidance_scale": 1.0},
        ),
        Model(
            key="ernie",
            name="ERNIE-Image Turbo",
            good_for="Following long prompts, counting, words in the picture",
            steps=8,
            licence="Apache-2.0",
            mflux_class="mflux.models.ernie_image:ErnieImage",
            mflux_config="ernie_image_turbo",
            weights=_tiers(
                "ernie-image-turbo", {"q4": (6.6, 16), "q6": (9.5, 24), "q8": (12.4, 36), "bf16": (23.1, 64)}
            ),
            hub=Weights("baidu/ERNIE-Image-Turbo", 31.6, 32),
            # The built-in prompt rewriter is off, so both engines draw the prompt as written
            hub_options={"guidance_scale": 1.0, "use_pe": False},
        ),
        Model(
            key="ming",
            name="Ming-Image Design",
            good_for="Best: posters, stories and scenes; slow",
            steps=12,
            licence="MIT",
            mflux_class="mflux.models.ming_image:MingImage",
            mflux_config="ming_image_design",
            weights={
                **_tiers("ming-image-0-1", {"q6": (19.4, 32)}),
                # Version 0.2 has no ready-made weights for mflux, so a smaller copy is made after the download. The
                # picture half at 8-bit and the text half at 5-bit are what mflux found to match the original.
                "q8": Weights(
                    "inclusionAI/Ming-Image-0.2-Design",
                    50.0,
                    48,  # peaks at 22 GB; not tried on a 36 GB Mac
                    skip=("assets/*",),
                    kept_as="Ming-Image-0.2-Design-q8-text-q5",
                    kept_gb=19.3,
                    shrink_options={"quantize": 8, "text_encoder_quantize": 5},
                ),
            },
            # Frees the 16B text encoder once the prompt is read, so both halves are never in memory together
            mflux_options={"low_ram": True},
        ),
        Model(
            key="flux3",
            name="FLUX 3 Image Klein",
            good_for="Highest-ranked here; restricted licence",
            steps=16,
            licence="FLUX Kommunity 1.0",
            mflux_class="mflux.models.flux3:Flux3Klein",
            mflux_config="flux3_image_klein",
            weights=_tiers("flux-3-image-klein", {"q6": (7.6, 32), "q8": (9.9, 36), "bf16": (18.5, 64)}),
            terms=(
                "FLUX 3 Image Klein is free for non-commercial use. Selling what you make with it is allowed only for "
                "people and companies with under US$5M yearly revenue, with conditions."
            ),
            terms_url="https://huggingface.co/black-forest-labs/flux-3-image-klein",
        ),
    )
}

DEFAULT = "z-image"
LEVEL_NAMES = {"draft": "klein", "balanced": "z-image", "best": "ming"}  # other names for the usual three choices


def get(key: str) -> Model:
    try:
        return MODELS[LEVEL_NAMES.get(key, key)]
    except KeyError:
        raise ImagegenError(
            f"There is no model called '{key}'. Choose from: {', '.join([*LEVEL_NAMES, *MODELS])}."
        ) from None


def parse(text: str) -> list[Model]:
    """'z-image,klein' or 'all'. 'all' leaves out models with a restricted licence."""
    if text.strip() == "all":
        return [m for m in MODELS.values() if not m.restricted]
    keys = [k.strip() for k in text.split(",") if k.strip()]
    if not keys:
        raise ImagegenError(f"Name at least one model: {', '.join(MODELS)}.")
    return list({m.key: m for m in map(get, keys)}.values())


def fits(ram_gb: int, weights: Weights) -> bool:
    # PCs report a little less than the memory they were sold with (62 for 64); Macs report it exactly
    return ram_gb * 1.05 >= weights.needs_gb


def choose(model: Model, ram_gb: int, engine: str, precision: str | None = None) -> tuple[str, Weights]:
    """The precision and weights for this machine, or the forced precision."""
    if engine != "mflux":
        if model.hub is None:
            raise ImagegenError(f"{model.name} runs only on Apple Silicon. Try: z-image, klein or ernie.")
        if precision not in (None, "bf16"):
            raise ImagegenError("On this machine models run at full precision only; leave out --precision.")
        if precision is None and not fits(ram_gb, model.hub):
            raise ImagegenError(_too_small(model, ram_gb, model.hub.needs_gb))
        return "bf16", model.hub
    if precision is not None:
        if precision not in model.weights:
            raise ImagegenError(f"{model.name} comes in: {', '.join(model.weights)}.")
        return precision, model.weights[precision]
    for level in reversed(LEVELS):
        if level in model.weights and fits(ram_gb, model.weights[level]):
            return level, model.weights[level]
    raise ImagegenError(_too_small(model, ram_gb, min(w.needs_gb for w in model.weights.values())))


def _too_small(model: Model, ram_gb: int, needs: int) -> str:
    return (
        f"{model.name} needs a machine with about {needs} GB of memory; this one has {ram_gb} GB. "
        "Pick a smaller model (see: imagegen models), or force it with --precision."
    )
