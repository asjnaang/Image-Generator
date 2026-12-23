import json

import pytest
from PIL import Image

from imagegen import cli, runner, weights

PROMPTS = {"one": "a fox", "two": {"prompt": "a hare", "aspect_ratio": "landscape", "base_resolution": 512}}


@pytest.fixture
def file(stub, tmp_path):
    path = tmp_path / "prompts.json"
    path.write_text(json.dumps(PROMPTS))
    return path


def test_a_bare_prompt_makes_pictures(stub, tmp_path, capsys):
    assert cli.main(["a red fox", "-n", "2", "--seed", "5", "--shape", "phone"]) == 0
    assert [m[4] for m in stub.made] == [5, 6]
    made = sorted((tmp_path / "output").glob("*.png"))
    assert len(made) == 2 and made[0].name.endswith("a_red_fox-5.png")
    assert "2 made." in capsys.readouterr().out


def test_batch_rerun_makes_only_what_changed(stub, file, tmp_path):
    run = ["batch", str(file), "-o", "out"]
    assert cli.main(run) == 0
    assert (tmp_path / "out/z-image/two.png").exists()
    assert cli.main(run) == 0
    assert len(stub.made) == 2
    file.write_text(json.dumps(PROMPTS | {"one": "a wolf"}))
    cli.main(run)
    assert [m[1] for m in stub.made[2:]] == ["a wolf"]
    cli.main([*run, "--seed", "1"])
    cli.main([*run, "--seed", "1", "--size", "768"])
    cli.main([*run, "--seed", "1", "--size", "768", "--precision", "q4"])
    assert len(stub.made) == 9
    cli.main([*run, "--seed", "1", "--size", "768", "--precision", "q4", "--overwrite"])
    assert len(stub.made) == 11


def test_picture_from_elsewhere_is_replaced(stub, file, tmp_path):
    target = tmp_path / "out/z-image/one.png"
    target.parent.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(target)
    (tmp_path / "out/z-image/two.png").write_bytes(b"not a png")
    cli.main(["batch", str(file), "-o", "out"])
    assert len(stub.made) == 2


def test_killed_while_saving_leaves_no_picture(tmp_path):
    class Dies:
        def save(self, path, **_):
            path.write_bytes(b"half")
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        runner.save(Dies(), tmp_path / "x.png", {})
    assert not (tmp_path / "x.png").exists()


def test_one_failure_does_not_stop_the_rest(stub, file, tmp_path, capsys):
    stub.broken_ernie = True
    file.write_text(json.dumps({"bad": "explode", "good": "a fox"}))
    assert cli.main(["batch", str(file), "-m", "ernie,klein,z-image", "-o", "out"]) == 1
    assert [m[0] for m in stub.made] == ["klein", "z-image"]
    captured = capsys.readouterr()
    assert "RuntimeError: out of memory" in captured.err and "bad weights" in captured.err
    assert "2 made, 4 failed." in captured.out
    page = (tmp_path / "out/compare.html").read_text()
    assert 'src="klein/good.png"' in page and "bad weights" in page


def test_only_one_model_is_loaded_at_a_time(stub, file, monkeypatch):
    seen = []
    close = stub.close
    monkeypatch.setattr(stub, "close", lambda self: (seen.append(stub.live), close(self)))
    cli.main(["batch", str(file), "-m", "all"])
    assert [m[0] for m in stub.made[::2]] == ["z-image", "klein", "ernie", "ming"]
    assert set(seen) == {1}


def test_restricted_licence_needs_a_yes(stub, file, monkeypatch, capsys):
    monkeypatch.setattr(weights, "local", lambda source: None)
    assert cli.main(["a fox", "-m", "flux3"]) == 1  # no terminal to answer in
    assert "in a terminal to agree" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert cli.main(["batch", str(file), "-m", "klein,flux3"]) == 1
    assert stub.made == []
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    assert cli.main(["a fox", "-m", "flux3"]) == 0


def test_stopping_keeps_finished_pictures(stub, file, monkeypatch, tmp_path):
    generate = stub.generate

    def stop_at_second(self, prompt, *rest):
        if prompt == "a hare":
            raise KeyboardInterrupt
        return generate(self, prompt, *rest)

    monkeypatch.setattr(stub, "generate", stop_at_second)
    assert cli.main(["batch", str(file), "-o", "out"]) == 130
    assert (tmp_path / "out/z-image/one.png").exists()


def test_models_table(stub, capsys):
    assert cli.main(["models", "--ram", "64"]) == 0
    out = capsys.readouterr().out
    assert "20.5 GB" in out and "bf16" in out
    cli.main(["models", "--ram", "8"])
    assert "too large" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args", [["x", "-n", "0"], ["x", "--seed", "-1"], ["x", "-m", "sdxl"], [" "], ["x", "--size", "9"]]
)
def test_bad_options_are_explained(stub, args, capsys):
    assert cli.main(args) == 1
    assert "Traceback" not in capsys.readouterr().err
