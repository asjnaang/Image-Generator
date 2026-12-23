import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from generate_images import translate  # noqa: E402


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (["p.json"], ["batch", "p.json", "-o", "assets"]),
        (["p.json", "out/"], ["batch", "p.json", "-o", "out/"]),
        (["p.json", "multi"], ["batch", "p.json", "-o", "assets", "-m", "all"]),
        (["p.json", "out/", "multi"], ["batch", "p.json", "-o", "out/", "-m", "all"]),
        ([], ["--help"]),
    ],
)
def test_v4_arguments(old, new):
    assert translate(old) == new


@pytest.mark.skipif(sys.platform == "win32", reason="shell launcher")
def test_launcher_runs_through_a_link_from_another_folder(tmp_path):
    (tmp_path / "studio").symlink_to(ROOT / "imagegen")
    done = subprocess.run([tmp_path / "studio", "models"], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert "z-image" in done.stdout
