"""The v4 command, kept so old scripts still work: python generate_images.py prompts.json [folder] [multi]

It hands over to ./imagegen. New work can call that directly; run it without arguments for help.
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def translate(old):
    """v4 arguments -> v5 arguments."""
    if not old:
        return ["--help"]
    places = [a for a in old[1:] if a != "multi"]
    return ["batch", old[0], "-o", places[0] if places else "assets"] + (["-m", "all"] if "multi" in old[1:] else [])


if __name__ == "__main__":
    start = (
        ["uv", "run", "--frozen", "--project", str(HERE), "imagegen"]
        if sys.platform == "win32"
        else [HERE / "imagegen"]
    )
    try:
        sys.exit(subprocess.run([*start, *translate(sys.argv[1:])]).returncode)
    except KeyboardInterrupt:
        sys.exit(130)
