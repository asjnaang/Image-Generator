import pytest
from PIL import Image

from imagegen import engines, hardware, weights


class StubEngine:
    """Stands in for a loaded model. Prompts can ask it to misbehave."""

    made = []

    def __init__(self, kind, model, source, folder):
        if model.key == "ernie" and StubEngine.broken_ernie:
            raise RuntimeError("bad weights")
        self.model = model
        StubEngine.live += 1

    broken_ernie = False
    live = 0

    def generate(self, prompt, width, height, seed, on_step):
        for step in range(self.model.steps):
            on_step(step + 1, self.model.steps)
        if "explode" in prompt:
            raise RuntimeError("out of memory")
        StubEngine.made.append((self.model.key, prompt, width, height, seed))
        return Image.new("RGB", (width, height), (seed % 256, 90, 160))

    def close(self):
        StubEngine.live -= 1


@pytest.fixture
def stub(monkeypatch, tmp_path):
    """A 36 GB Mac whose weights are all downloaded and whose engine is a stub."""
    StubEngine.made, StubEngine.live, StubEngine.broken_ernie = [], 0, False
    monkeypatch.setattr(engines, "create", StubEngine)
    monkeypatch.setattr(weights, "local", lambda source: tmp_path)
    monkeypatch.setattr(weights, "ensure", lambda source, name, engine, refresh=False: tmp_path)
    monkeypatch.setattr(hardware, "detect", lambda: hardware.Machine(36, "mflux"))
    monkeypatch.chdir(tmp_path)
    return StubEngine
