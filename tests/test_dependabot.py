import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_libraries_below_1_0_are_kept_out_of_the_shared_update():
    """There a minor update can break things, so it has to arrive, and be tested, on its own."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    ours = [*project["project"]["dependencies"], *project["dependency-groups"]["dev"]]
    names = {re.match(r"[\w.-]+", line)[0] for line in ours}
    locked = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]
    below = {p["name"] for p in locked if p["name"] in names and p["version"].startswith("0.")}
    settings = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    lists = re.findall(r"patterns: \[([a-z].*)\]", settings)  # left out of one group, and listed in the other
    assert below and [set(line.split(", ")) for line in lists] == [below, below]
