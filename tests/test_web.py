import http.client
import json
import threading
import time

import pytest

from imagegen import web, weights
from imagegen.errors import ImagegenError
from imagegen.hardware import Machine


@pytest.fixture
def site(stub, tmp_path):
    http_server = web.server(Machine(36, "mflux"), tmp_path / "out", 0)
    threading.Thread(target=http_server.serve_forever, daemon=True).start()
    port = http_server.server_address[1]

    def ask(method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
        connection.request(method, path, json.dumps(body) if isinstance(body, dict) else body, headers)
        answer = connection.getresponse()
        data = answer.read()
        return answer.status, json.loads(data) if "json" in answer.headers["Content-Type"] else data

    ask.port = port
    yield ask
    http_server.shutdown()
    http_server.server_close()


def wait(site, phase="idle"):
    for _ in range(500):
        state = site("GET", "/api/state")[1]
        if state["phase"] == phase:
            return state
        time.sleep(0.01)
    raise AssertionError(state)


def test_make_and_show(site):
    assert b"Image studio" in site("GET", "/")[1]
    assert site("POST", "/api/make", {"prompt": "a fox", "count": 2, "seed": 3, "shape": "phone"})[0] == 200
    wait(site)
    pictures = site("GET", "/api/pictures")[1]
    assert {p["recipe"]["seed"] for p in pictures} == {3, 4}
    assert {p["shape"] for p in pictures} == {"phone"}  # "Use these settings" needs it: same seed, same picture
    assert site("GET", "/pictures/" + pictures[0]["file"])[1].startswith(b"\x89PNG")


def test_failure_is_shown_and_the_worker_lives_on(site):
    site("POST", "/api/make", {"prompt": "explode"})
    assert "out of memory" in wait(site, "failed")["error"]
    assert site("POST", "/api/make", {"prompt": "a fox"})[0] == 200
    wait(site)


def test_busy_and_stop(site, stub, monkeypatch):
    go = threading.Event()
    generate = stub.generate

    def slow(self, prompt, w, h, seed, on_step):
        on_step(1, 9)
        go.wait(5)
        return generate(self, prompt, w, h, seed, on_step)

    monkeypatch.setattr(stub, "generate", slow)
    site("POST", "/api/make", {"prompt": "a fox", "count": 4})
    assert wait(site, "drawing")["count"] == 4  # a reloaded page asks this and carries on showing progress
    status, answer = site("POST", "/api/make", {"prompt": "another"})
    assert status == 400 and "being made" in answer["error"]
    site("POST", "/api/stop")
    go.set()
    wait(site)
    assert stub.made == []


def test_stop_cuts_a_download_off_and_the_next_order_starts_again(site, monkeypatch):
    cuts = []

    def download(source, name, engine, refresh=False):
        cuts.append(threading.Event())
        assert cuts[-1].wait(5)
        raise RuntimeError("aborted")  # any error: which one the library raises is its own business

    monkeypatch.setattr(weights, "local", lambda source: None)
    monkeypatch.setattr(weights, "ensure", download)
    monkeypatch.setattr(weights, "abort", lambda: cuts[-1].set() if cuts else None)
    for number in (1, 2):
        assert site("POST", "/api/make", {"prompt": "a fox"})[0] == 200
        wait(site, "downloading")
        site("POST", "/api/stop")
        assert "error" not in wait(site)  # stopped by the person, so not a failure
        assert len(cuts) == number


def test_the_page_offers_stop_during_a_download(site):
    assert b'$("stop").hidden = !busy;' in site("GET", "/")[1]


def test_other_websites_are_kept_out(site):
    order = {"prompt": "a fox"}
    assert site("POST", "/api/make", order, Origin="https://evil.example")[0] == 403
    assert site("GET", "/api/pictures", Host=f"evil.example:{site.port}")[0] == 403
    assert site("POST", "/api/make", "prompt=x", Content_Type="text/plain")[0] == 415
    assert site("POST", "/api/make", order, Origin=f"http://127.0.0.1:{site.port}")[0] == 200


def test_files_outside_the_output_folder_stay_private(site, tmp_path):
    (tmp_path / "secret.png").write_bytes(b"secret")
    for path in ("../secret.png", "%2e%2e/secret.png", "%2e%2e%2fsecret.png", str(tmp_path / "secret.png")):
        assert site("GET", f"/pictures/{path}")[0] == 404


@pytest.mark.parametrize(
    "order",
    [{}, {"prompt": " "}, {"prompt": "x", "count": 9}, {"prompt": "x", "seed": "1"}, {"prompt": "x", "shape": "round"},
     {"prompt": "x", "model": "sdxl"}, {"prompt": "x", "size": 5000}, "[]", "{"],
)  # fmt: skip
def test_bad_orders_are_explained(site, order):
    status, answer = site("POST", "/api/make", order)
    assert status == 400 and answer["error"]


@pytest.mark.parametrize("port", [-1, 65536])
def test_impossible_port_is_explained(tmp_path, port):
    with pytest.raises(ImagegenError, match="65535"):
        web.server(Machine(36, "mflux"), tmp_path, port)
