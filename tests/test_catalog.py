import pytest

from imagegen import catalog
from imagegen.errors import ImagegenError


@pytest.mark.parametrize(
    ("ram", "level"),
    [
        (16, "q4"),
        (18, "q4"),
        (24, "q6"),
        (32, "q6"),
        (36, "q8"),
        (48, "q8"),
        (62, "q8"),
        (64, "bf16"),
        (128, "bf16"),
    ],
)
def test_default_model_precision_follows_memory(ram, level):
    if ram == 62:  # a 64 GB PC reports about 62
        level = "bf16"
    assert catalog.choose(catalog.get(catalog.DEFAULT), ram, "mflux")[0] == level


def test_36_and_64_gb_run_every_model():
    at_36 = {m.key: catalog.choose(m, 36, "mflux")[0] for m in catalog.MODELS.values()}
    assert at_36 == {"z-image": "q8", "klein": "q8", "ernie": "q8", "ming": "q6", "flux3": "q8"}
    at_64 = {m.key: catalog.choose(m, 64, "mflux")[0] for m in catalog.MODELS.values()}
    assert at_64 == {"z-image": "bf16", "klein": "bf16", "ernie": "bf16", "ming": "q8", "flux3": "bf16"}


def test_too_little_memory_says_so_and_can_be_forced():
    model = catalog.get("z-image")
    with pytest.raises(ImagegenError, match="needs a machine with about 16 GB.*this one has 8 GB"):
        catalog.choose(model, 8, "mflux")
    assert catalog.choose(model, 8, "mflux", "q4")[1].repo == "mflux-community/z-image-turbo-mflux-q4"


def test_other_machines_use_the_original_weights():
    assert catalog.choose(catalog.get("klein"), 32, "diffusers")[1].repo == "black-forest-labs/FLUX.2-klein-4B"
    with pytest.raises(ImagegenError, match="only on Apple Silicon"):
        catalog.choose(catalog.get("ming"), 128, "diffusers")
    with pytest.raises(ImagegenError, match="full precision only"):
        catalog.choose(catalog.get("klein"), 128, "diffusers", "q8")


def test_all_leaves_out_restricted_licences():
    assert "flux3" not in [m.key for m in catalog.parse("all")]
    assert [m.key for m in catalog.parse("klein, z-image,klein")] == ["klein", "z-image"]
    for text in ("", "sdxl"):
        with pytest.raises(ImagegenError):
            catalog.parse(text)


def test_the_three_levels_name_models_and_repeats_count_once():
    assert [m.key for m in catalog.parse("draft,balanced,best,klein")] == ["klein", "z-image", "ming"]
    with pytest.raises(ImagegenError, match="draft, balanced, best, z-image"):
        catalog.parse("nicest")
