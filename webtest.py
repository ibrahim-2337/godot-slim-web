"""Exports a project twice, with the official engine and with a slim one, runs both in headless Chrome and compares.

An error counts against the slim engine only if the official engine doesn't show it too.
"""
from __future__ import annotations

import base64
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
)

# Runs inside the game's page before the engine loads.
HOOK = """<script>
window.H = {errors: [], log: [], sounds: 0, draws: 0, frames: 0, busy: 0, want: null};
for (const level of ['error', 'warn', 'log']) {
  const original = console[level];
  console[level] = (...a) => { (level === 'log' ? H.log : H.errors).push(a.join(' ').slice(0, 600)); original.apply(console, a); };
}
window.addEventListener('error', e => H.errors.push('page: ' + e.message));
const start = AudioBufferSourceNode.prototype.start;
AudioBufferSourceNode.prototype.start = function (...a) { H.sounds++; return start.apply(this, a); };
for (const name of ['drawArrays', 'drawElements', 'drawArraysInstanced', 'drawElementsInstanced']) {
  const draw = WebGL2RenderingContext.prototype[name];
  WebGL2RenderingContext.prototype[name] = function (...a) { H.draws++; return draw.apply(this, a); };
}
const nextFrame = window.requestAnimationFrame.bind(window);
window.requestAnimationFrame = callback => nextFrame(t => {
  const before = H.draws, began = performance.now();
  callback(t);
  H.frames++; H.busy += performance.now() - began;
  if (H.want && H.draws > before) { const send = H.want; H.want = null; send(document.querySelector('canvas').toDataURL('image/png')); }
});
</script>"""

PAGE = """<!doctype html><title>slim test</title><body style="margin:0"><iframe id="g" width="1152" height="648" style="border:0"></iframe><script>
const steps = %s, seconds = %s, until = %s;
const wait = ms => new Promise(done => setTimeout(done, ms));
(async () => {
  const frame = document.getElementById('g');
  frame.src = '/index.html';
  await new Promise(done => frame.onload = done);
  const game = frame.contentWindow, began = performance.now();
  game.focus();
  while (!game.H.draws && performance.now() - began < 60000) await wait(20);
  const result = {started: game.H.draws > 0, start_ms: Math.round(performance.now() - began)};
  await wait(2500);
  for (const step of steps) {
    if (step.startsWith('wait:')) { await wait(+step.slice(5)); continue; }
    const key = step.startsWith('Key') ? step.slice(3).toLowerCase() : step;
    for (const type of ['keydown', 'keyup']) {
      game.document.querySelector('canvas').dispatchEvent(new game.KeyboardEvent(type, {code: step, key, bubbles: true}));
      await wait(80);
    }
    await wait(120);
  }
  const waiting = performance.now();
  while (until && !game.H.log.some(line => line.includes(until)) && performance.now() - waiting < 900000) await wait(200);
  Object.assign(game.H, {frames: 0, busy: 0});
  const measured = performance.now();
  await wait(seconds * 1000);
  result.fps = Math.round(game.H.frames / (performance.now() - measured) * 1000);
  result.frame_ms = +(game.H.busy / Math.max(1, game.H.frames)).toFixed(2);
  result.picture = await Promise.race([new Promise(done => game.H.want = done), wait(3000).then(() => '')]);
  Object.assign(result, {sounds: game.H.sounds, errors: game.H.errors, log: game.H.log});
  await fetch('/result', {method: 'POST', body: JSON.stringify(result)});
})().catch(e => fetch('/result', {method: 'POST', body: JSON.stringify({started: false, errors: ['test page: ' + e], log: []})}));
</script>"""


class TestError(Exception):
    pass


def find_chrome(given: str | None) -> str:
    for candidate in ([given] if given else CHROME_PATHS):
        if path := shutil.which(candidate):
            return path
    raise TestError("Chrome not found. Pass its path with --chrome.")


def run_page(folder: Path, chrome: str, steps: list[str], seconds: float, until: str) -> dict:
    """Plays one exported game in headless Chrome and returns what happened."""
    done = threading.Event()
    result: dict = {}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if path == "/slim-test":
                self.page(PAGE % (json.dumps(steps), seconds, json.dumps(until)))
            elif path == "/index.html":
                self.page((folder / "index.html").read_text(encoding="utf-8").replace("<head>", "<head>" + HOOK, 1))
            else:
                super().do_GET()

        def do_POST(self) -> None:
            result.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()
            done.set()

        def end_headers(self) -> None:
            # Threaded exports only start on isolated pages.
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
            super().end_headers()

        def page(self, html: str) -> None:
            data = html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        browser = subprocess.Popen(
            [chrome, "--headless=new", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
             "--disable-background-networking", "--mute-audio", "--autoplay-policy=no-user-gesture-required",
             "--window-size=1152,648", "--remote-debugging-port=0", f"http://127.0.0.1:{server.server_port}/slim-test"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            limit = 90 + seconds + (900 if until else 0) + sum(int(s[5:]) / 1000 if s.startswith("wait:") else 0.3 for s in steps)
            if not done.wait(limit):
                raise TestError(f"The game in {folder.name} gave no answer within {limit:.0f} seconds.")
        finally:
            browser.terminate()
            browser.wait()
            server.shutdown()
    return result


def set_template(presets: str, template: str) -> str:
    """The export presets with the release template of every Web preset set."""
    def change(match: re.Match[str]) -> str:
        body = match.group(0)
        if 'platform="Web"' not in body:
            return body
        return re.sub(r'custom_template/release=".*?"', lambda _: f'custom_template/release="{template}"', body)

    # A preset's options section belongs to the preset before it.
    return re.sub(r"^\[preset\.(\d+)\]\n.*?(?=^\[preset\.\d+\]\n|\Z)", change, presets, flags=re.M | re.S)


def export(project: Path, template: str, out: Path, godot: str, preset: str) -> list[str]:
    presets = project / "export_presets.cfg"
    presets.write_text(set_template(presets.read_text(encoding="utf-8"), template), encoding="utf-8")
    out.mkdir(parents=True)
    run = subprocess.run([godot, "--headless", "--path", str(project), "--export-release", preset, str(out / "index.html")],
                         capture_output=True, text=True)
    if not (out / "index.wasm").exists():
        raise TestError(f"The export failed:\n{(run.stdout + run.stderr)[-2000:]}")
    return [line for line in (run.stdout + run.stderr).splitlines() if "ERROR" in line]


def preset_name(project: Path) -> str:
    path = project / "export_presets.cfg"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for body in re.findall(r"^\[preset\.\d+\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S):
        if 'platform="Web"' in body:
            return re.search(r'^name="(.*)"$', body, re.M).group(1)  # type: ignore[union-attr]
    raise TestError("The project has no Web export preset. Add one in Project > Export.")


def compare(project: Path, template: Path, pictures: Path, godot: str, chrome: str | None, steps: list[str], seconds: float, until: str) -> bool:
    browser, preset = find_chrome(chrome), preset_name(project)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        # The project itself stays untouched.
        copy = Path(temp) / "project"
        shutil.copytree(project, copy, ignore=shutil.ignore_patterns(".git", ".godot", "node_modules"))
        slim_copy = Path(temp) / "template.zip"
        shutil.copy(template, slim_copy)
        subprocess.run([godot, "--headless", "--path", str(copy), "--import"], capture_output=True)
        results = {}
        for name, path in (("official", ""), ("slim", slim_copy.as_posix())):
            out = Path(temp) / name
            print(f"Exporting with the {name} engine and playing it...", flush=True)
            export(copy, path, out, godot, preset)
            results[name] = run_page(out, browser, steps, seconds, until)
            results[name]["wasm"] = (out / "index.wasm").stat().st_size
            if picture := results[name].pop("picture", ""):
                pictures.mkdir(parents=True, exist_ok=True)
                (pictures / f"{name}.png").write_bytes(base64.b64decode(picture.split(",")[1]))
            time.sleep(1)

    official, slim = results["official"], results["slim"]
    print(f"\n{'':18}{'official':>12}{'slim':>12}")
    for label, key in (("engine, bytes", "wasm"), ("first picture, ms", "start_ms"), ("frames a second", "fps"),
                       ("work a frame, ms", "frame_ms"), ("sounds started", "sounds"), ("errors", "errors")):
        values = [len(r[key]) if isinstance(r.get(key), list) else r.get(key, "-") for r in (official, slim)]
        print(f"{label:18}{values[0]:>12}{values[1]:>12}")
    new = [e for e in dict.fromkeys(slim["errors"]) if e not in official["errors"]]
    missing = [line for line in dict.fromkeys(official["log"]) if line not in slim["log"] and not line.startswith(("Godot Engine", "OpenGL API", "Build configuration"))]
    for line in new:
        print(f"\nOnly with the slim engine: {line}")
    if until:
        for name, result in results.items():
            print(f"\nThe game's last word on the {name} engine: " + next((x for x in result["log"] if until in x), "nothing"))
        missing = [line for line in missing if until not in line]
    for line in missing:
        print(f"\nPrinted only with the official engine: {line}")
    if pictures.exists():
        print(f"\nPictures: {pictures}")
    ok = bool(slim["started"]) and not new
    if until and not any(until in line for line in slim["log"]):
        print(f'\nThe slim engine never printed "{until}".')
        ok = False
    if official["sounds"] and not slim["sounds"]:
        print("\nThe slim engine played no sound.")
        ok = False
    print("\nPASS: no new errors." if ok else "\nFAIL: this engine is missing something the game uses. Name it with --keep and build again.")
    return ok
