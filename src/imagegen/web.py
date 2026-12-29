"""The studio in a browser: one page on this machine only, on Python's own web server."""

from __future__ import annotations

import json
import queue
import random
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import unquote, urlsplit

from imagegen import catalog, prompts, weights
from imagegen.errors import Cancelled, ImagegenError
from imagegen.hardware import Machine
from imagegen.runner import Events, Studio, read_recipe

HOST = "127.0.0.1"
RECENT = 60


class Desk:
    """One queue and one worker. The worker thread loads and draws, because MLX needs both on the same thread."""

    def __init__(self, machine: Machine, output: Path):
        self.machine, self.output = machine, output.resolve()
        self._orders: queue.Queue[tuple[catalog.Model, list[prompts.Job]]] = queue.Queue()
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._state: dict[str, object] = {"phase": "idle"}
        self._source: catalog.Weights | None = None
        threading.Thread(target=self._work, daemon=True).start()

    def order(self, wish: dict[str, object]) -> None:
        model = catalog.get(str(wish.get("model") or catalog.DEFAULT))
        prompt = str(wish.get("prompt") or "").strip()
        if not prompt:
            raise ImagegenError("Write what you want to see.")
        count, seed = wish.get("count", 1), wish.get("seed")
        if type(count) is not int or not 1 <= count <= 8:
            raise ImagegenError("Pick 1 to 8 pictures.")
        if seed is None:
            seed = random.randrange(2**31)
        if type(seed) is not int or not 0 <= seed < 2**32 - 8:
            raise ImagegenError("The seed must be a whole number, 0 or more.")
        size = wish.get("size")
        width, height = prompts.dimensions(str(wish.get("shape") or "square"), size)  # type: ignore[arg-type]
        _, source = catalog.choose(model, self.machine.ram_gb, self.machine.engine)
        if model.restricted and not weights.local(source):
            raise ImagegenError(f"Run this in a terminal first, to read its terms: imagegen download {model.key}")
        stamp, name = datetime.now().strftime("%Y%m%d-%H%M%S"), prompts.safe_name(prompt, 40)
        jobs = [prompts.Job(f"{stamp}-{name}-{s}", prompt, width, height, s) for s in range(seed, seed + count)]
        with self._lock:
            if self._state["phase"] not in ("idle", "failed"):
                raise ImagegenError("A picture is being made. Wait for it, or stop it first.")
            self._cancel.clear()
            self._state = {"phase": "starting", "model": model.name, "number": 1, "count": count}
        self._orders.put((model, jobs))

    def cancel(self) -> None:
        self._cancel.set()
        threading.Thread(target=self._cut_download, daemon=True).start()

    def _cut_download(self) -> None:
        # Again until it has ended: the library moves on to the next file when one is cut off
        while self._cancel.is_set() and self.state()["phase"] in ("starting", "downloading"):
            weights.abort()
            time.sleep(0.5)

    def state(self) -> dict[str, object]:
        with self._lock:
            state, source = dict(self._state), self._source
        if state["phase"] == "downloading" and source:
            got = weights.downloaded_bytes(source.repo) / weights.GB
            state.update(got_gb=round(min(got, source.download_gb), 1), total_gb=source.download_gb)
        return state

    def _set(self, **changes: object) -> None:
        with self._lock:
            self._state = {**self._state, **changes}

    def _step(self, step: int, steps: int) -> None:
        if self._cancel.is_set():
            raise Cancelled
        self._set(step=step, steps=steps)

    def _work(self) -> None:
        def on_model(model, level, source, download) -> None:
            self._source = source
            self._set(phase="downloading" if download else "loading")

        def on_start(model, job, number, count) -> None:
            if self._cancel.is_set():
                raise Cancelled
            self._set(phase="drawing", number=number, count=count, step=0, steps=model.steps)

        studio = Studio(
            self.machine,
            Events(
                model=on_model,
                shrinking=lambda m, w: self._set(phase="loading"),
                loading=lambda m: self._set(phase="loading"),
                start=on_start,
                step=self._step,
            ),
        )
        while True:
            model, jobs = self._orders.get()
            try:
                made = studio.run([model], jobs, lambda m, j: self.output / f"{j.name}.png")
                if self._cancel.is_set():  # a download that was cut off counts as failed there
                    raise Cancelled
                failed = next((p.error for p in made if p.status == "failed"), None)
                end = {"phase": "failed", "error": failed} if failed else {"phase": "idle"}
            except Cancelled:
                end = {"phase": "idle"}
            except Exception as e:  # the worker has to outlive anything a picture can do
                stopped = self._cancel.is_set()
                end = {"phase": "idle"} if stopped else {"phase": "failed", "error": f"{type(e).__name__}: {e}"}
            with self._lock:
                self._state = end

    def models(self) -> list[dict[str, object]]:
        found = []
        for m in catalog.MODELS.values():
            try:
                level, source = catalog.choose(m, self.machine.ram_gb, self.machine.engine)
            except ImagegenError:
                continue
            ready = weights.local(source) is not None
            if m.restricted and not ready:
                continue
            found.append(
                {"key": m.key, "name": m.name, "about": m.good_for, "precision": level, "ready": ready,
                 "download_gb": source.download_gb, "default": m.key == catalog.DEFAULT}
            )  # fmt: skip
        return found

    def pictures(self) -> list[dict[str, object]]:
        found = []
        for path in self.output.rglob("*.png"):
            try:
                found.append((path.stat().st_mtime, path))
            except FileNotFoundError:
                continue
        found.sort(reverse=True)
        shown = []
        for _, path in found[:RECENT]:
            recipe = read_recipe(path)
            shape = prompts.shape_of(recipe.get("width"), recipe.get("height")) if recipe else None
            shown.append({"file": path.relative_to(self.output).as_posix(), "recipe": recipe, "shape": shape})
        return shown

    def picture(self, name: str) -> bytes | None:
        path = (self.output / name).resolve()
        if path.suffix != ".png" or not path.is_relative_to(self.output) or not path.is_file():
            return None
        return path.read_bytes()


def _handler(desk: Desk) -> type[BaseHTTPRequestHandler]:
    page = files("imagegen").joinpath("page.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if not self._ours():
                return
            path = unquote(urlsplit(self.path).path)
            if path == "/":
                self._send(200, page, "text/html; charset=utf-8")
            elif path == "/api/state":
                self._json(200, desk.state())
            elif path == "/api/models":
                self._json(200, {"models": desk.models(), "shapes": list(prompts.SHAPES)})
            elif path == "/api/pictures":
                self._json(200, desk.pictures())
            elif path.startswith("/pictures/") and (data := desk.picture(path.removeprefix("/pictures/"))):
                self._send(200, data, "image/png")
            else:
                self._json(404, {"error": "Not found."})

        def do_POST(self) -> None:
            if not self._ours():
                return
            # A form on another site can't send this type without the browser asking us first, and we never agree
            if self.headers.get_content_type() != "application/json":
                return self._json(415, {"error": "Send JSON."})
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length)) if 0 < length < 100_000 else {}
                if not isinstance(body, dict):
                    raise ValueError
                if self.path == "/api/make":
                    desk.order(body)
                elif self.path == "/api/stop":
                    desk.cancel()
                else:
                    return self._json(404, {"error": "Not found."})
            except ImagegenError as e:
                return self._json(400, {"error": str(e)})
            except ValueError:
                return self._json(400, {"error": "That request wasn't valid JSON."})
            self._json(200, {"ok": True})

        def _ours(self) -> bool:
            """Only this page, at this address: keeps other websites open in the browser out."""
            port = self.server.server_address[1]
            names = {f"{HOST}:{port}", f"localhost:{port}"}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") in names and (origin is None or origin.removeprefix("http://") in names):
                return True
            self._json(403, {"error": "Open the studio from its own address."})
            return False

        def _json(self, status: int, data: object) -> None:
            self._send(status, json.dumps(data).encode(), "application/json")

        def _send(self, status: int, data: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args) -> None:
            pass

    return Handler


def server(machine: Machine, output: Path, port: int) -> ThreadingHTTPServer:
    if not 0 <= port <= 65535:
        raise ImagegenError("--port goes from 0 to 65535.")
    try:
        return ThreadingHTTPServer((HOST, port), _handler(Desk(machine, output)))
    except OSError:
        raise ImagegenError(f"Port {port} is in use. Try another: imagegen ui --port {port + 1}") from None


def serve(machine: Machine, output: Path, port: int, open_browser: bool = True) -> int:
    with server(machine, output, port) as http:
        address = f"http://{HOST}:{http.server_address[1]}"
        print(f"The studio is open at {address}\nPictures are saved in {output.resolve()}\nPress Ctrl+C to close it.")
        if open_browser:
            threading.Thread(target=lambda: (time.sleep(0.3), webbrowser.open(address)), daemon=True).start()
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            weights.abort()  # a download would keep the program open until it finished
            print("\nClosed.")
    return 0
