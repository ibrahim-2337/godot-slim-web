"""Exports a project twice, with the official engine and with a slim one, runs both in headless Chrome and compares.

An error counts against the slim engine only if the official engine doesn't show it too.
"""
from __future__ import annotations

import base64
import functools
import gzip
import http.server
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
)

SMALL = (288, 162)  # pictures are compared at a quarter of their size

# Runs inside the game's page before the engine loads.
HOOK = """<script>
window.H = {errors: [], log: [], sounds: 0, draws: 0, frames: 0, busy: 0};
// Keeps the last picture readable, for games that stop drawing when nothing moves.
const getContext = HTMLCanvasElement.prototype.getContext;
HTMLCanvasElement.prototype.getContext = function (kind, options) {
  return getContext.call(this, kind, kind === 'webgl2' ? {...options, preserveDrawingBuffer: true} : options);
};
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
  const began = performance.now();
  callback(t);
  H.frames++; H.busy += performance.now() - began;
});
H.picture = () => {
  const canvas = document.querySelector('canvas'), small = document.createElement('canvas');
  [small.width, small.height] = [%d, %d];
  const context = small.getContext('2d');
  context.imageSmoothingQuality = 'high';
  context.drawImage(canvas, 0, 0, small.width, small.height);
  const pixels = context.getImageData(0, 0, small.width, small.height).data;
  return [canvas.toDataURL('image/png'), btoa(Array.from(pixels, p => String.fromCharCode(p)).join(''))];
};
</script>""" % SMALL

PAGE = """<!doctype html><title>slim test</title><body style="margin:0"><iframe id="g" width="%d" height="%d" style="border:0"></iframe><script>
const steps = %s, seconds = %s, until = %s, patience = %s;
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
    if (step.startsWith('click:')) {
      const [clientX, clientY] = step.slice(6).split(',').map(Number), canvas = game.document.querySelector('canvas');
      for (const [kind, type] of [['PointerEvent', 'pointermove'], ['MouseEvent', 'mousedown'], ['MouseEvent', 'mouseup']]) {
        canvas.dispatchEvent(new game[kind](type, {clientX, clientY, button: 0, bubbles: true}));
        await wait(80);
      }
      await wait(120);
      continue;
    }
    if (step.startsWith('tap:')) {
      const [clientX, clientY] = step.slice(4).split(',').map(Number), canvas = game.document.querySelector('canvas');
      if (!game.Touch) throw new Error('this browser has no touch input');
      const finger = new game.Touch({identifier: 1, target: canvas, clientX, clientY});
      for (const [type, touches] of [['touchstart', [finger]], ['touchend', []]]) {
        canvas.dispatchEvent(new game.TouchEvent(type, {touches, targetTouches: touches, changedTouches: [finger], bubbles: true, cancelable: true}));
        await wait(80);
      }
      await wait(120);
      continue;
    }
    const key = step.startsWith('Key') ? step.slice(3).toLowerCase() : step;
    for (const type of ['keydown', 'keyup']) {
      game.document.querySelector('canvas').dispatchEvent(new game.KeyboardEvent(type, {code: step, key, bubbles: true}));
      await wait(80);
    }
    await wait(120);
  }
  const waiting = performance.now();
  while (until && result.started && !game.H.log.some(line => line.includes(until)) && performance.now() - waiting < patience * 1000) await wait(200);
  Object.assign(game.H, {frames: 0, busy: 0});
  const measured = performance.now();
  await wait(seconds * 1000);
  result.fps = Math.round(game.H.frames / (performance.now() - measured) * 1000);
  result.frame_ms = +(game.H.busy / Math.max(1, game.H.frames)).toFixed(2);
  result.picture = game.H.picture();
  Object.assign(result, {sounds: game.H.sounds, errors: game.H.errors, log: game.H.log});
  await fetch('/result', {method: 'POST', body: JSON.stringify(result)});
})().catch(e => fetch('/result', {method: 'POST', body: JSON.stringify({started: false, errors: ['test page: ' + e], log: []})}));
</script>"""


class TestError(Exception):
    pass


def find_browser(given: str | None) -> str:
    for candidate in ([given] if given else CHROME_PATHS):
        if path := shutil.which(candidate):
            return path
    raise TestError(f"{given or 'Chrome'} not found. Pass the path of Chrome or Firefox with --browser.")


FIREFOX_SETTINGS = """user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("dom.w3c_touch_events.enabled", 1);
user_pref("webgl.force-enabled", true);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("privacy.resistFingerprinting", false);
"""


def browser_command(browser: str, profile: str, size: tuple[int, int], url: str) -> list[str]:
    """Starts Firefox or a Chrome-like browser without a window, with a fresh profile."""
    width, height = max(size[0], 500), size[1] + 100
    if "firefox" in Path(browser).name.lower():
        (Path(profile) / "user.js").write_text(FIREFOX_SETTINGS)
        command = [browser, "--no-remote", "--profile", profile, "--width", str(width), "--height", str(height), url]
        if sys.platform == "linux" and shutil.which("xvfb-run"):
            # Without a graphics card, Firefox only has WebGL on a screen, so this gives it one nobody sees.
            return ["xvfb-run", "-a", "-s", f"-screen 0 {width + 100}x{height + 100}x24", *command]
        return [command[0], "--headless", *command[1:]]
    return [browser, "--headless=new", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-background-networking", "--mute-audio", "--autoplay-policy=no-user-gesture-required",
            "--enable-unsafe-swiftshader",  # draws without a graphics card, as on a build server
            f"--window-size={width},{height}", "--remote-debugging-port=0", url]


def run_page(folder: Path, chrome: str, steps: list[str], seconds: float, until: str, size: tuple[int, int], patience: float) -> dict:
    """Plays one exported game in headless Chrome and returns what happened."""
    done = threading.Event()
    result: dict = {}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if path == "/slim-test":
                self.page(PAGE % (*size, json.dumps(steps), seconds, json.dumps(until), patience))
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
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile, tempfile.TemporaryFile() as said:
        browser = subprocess.Popen(
            browser_command(chrome, profile, size, f"http://127.0.0.1:{server.server_port}/slim-test"),
            stdout=said, stderr=said, start_new_session=True)
        try:
            limit = 120 + seconds + (patience if until else 0) + sum(int(s[5:]) / 1000 if s.startswith("wait:") else 0.3 for s in steps)
            if not done.wait(limit):
                said.seek(0)
                raise TestError(f"The game on the {folder.name} engine gave no answer within {limit:.0f} seconds. The browser said:\n"
                                + said.read().decode(errors="replace")[-1500:])
        finally:
            os.killpg(browser.pid, signal.SIGTERM)  # with everything it started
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


DEFAULT_PRESET = """[preset.{0}]

name="Web"
platform="Web"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path=""

[preset.{0}.options]

custom_template/debug=""
custom_template/release=""
variant/extensions_support=false
variant/thread_support=false
vram_texture_compression/for_desktop=true
"""


def web_preset_name(project: Path) -> str:
    """The name of the project's first Web export preset. A project without one gets Godot's default."""
    path = project / "export_presets.cfg"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for body in re.findall(r"^\[preset\.\d+\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S):
        if 'platform="Web"' in body:
            return re.search(r'^name="(.*)"$', body, re.M).group(1)  # type: ignore[union-attr]
    number = len(re.findall(r"^\[preset\.\d+\]$", text, re.M))
    path.write_text(text + DEFAULT_PRESET.format(number), encoding="utf-8")
    return "Web"


def difference(one: str, other: str) -> float:
    """Percent of the screen that differs between two small pictures.

    A cell only counts if nothing like it is next to its place in the other picture, because the smaller text engine
    spaces some letters up to a pixel differently.
    """
    width, height = SMALL
    a, b = base64.b64decode(one), base64.b64decode(other)

    def close(p: bytes, i: int, q: bytes, j: int) -> bool:
        return all(abs(p[i * 4 + c] - q[j * 4 + c]) <= 24 for c in range(3))

    def found_near(p: bytes, i: int, q: bytes) -> bool:
        x, y = i % width, i // width
        return any(close(p, i, q, v * width + u) for v in range(max(0, y - 1), min(height, y + 2)) for u in range(max(0, x - 1), min(width, x + 2)))

    return 100 * sum(not close(a, i, b, i) and not (found_near(a, i, b) and found_near(b, i, a)) for i in range(width * height)) / (width * height)


def check_official(result: dict, until: str) -> None:
    """Stops at once if even the official engine doesn't get there, because then the comparison proves nothing."""
    said = "\n".join((result["errors"] + result["log"])[-12:]) or "nothing"
    if not result["started"]:
        raise TestError(f"The game never drew anything on the official engine. It said:\n{said}")
    if until and not any(until in line for line in result["log"]):
        raise TestError(f'The official engine never printed "{until}" either. The last it said:\n{said}')


def compare(project: Path, template: Path, pictures: Path, godot: str, chrome: str | None, steps: list[str], seconds: float, until: str,
            size: tuple[int, int] = (1152, 648), patience: float = 900) -> int:
    """0 if the slim engine passes, 1 if it fails, 2 if only the pictures differ and someone has to look."""
    browser = find_browser(chrome)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        # The project itself stays untouched.
        copy = Path(temp) / "project"
        shutil.copytree(project, copy, ignore=shutil.ignore_patterns(".git", ".godot", "node_modules"))
        preset = web_preset_name(copy)
        slim_copy = Path(temp) / "template.zip"
        shutil.copy(template, slim_copy)
        subprocess.run([godot, "--headless", "--path", str(copy), "--import"], capture_output=True)
        results, small = {}, {}
        for name, path in (("official", ""), ("slim", slim_copy.as_posix())):
            print(f"Exporting with the {name} engine and playing it...", flush=True)
            export(copy, path, Path(temp) / name, godot, preset)
        # The official engine plays twice, to see how much two pictures of this game differ by themselves.
        for name in ("official", "slim", "official again"):
            out = Path(temp) / name.split()[0]
            results[name] = run_page(out, browser, steps, seconds, until, size, patience)
            if name == "official":
                check_official(results[name], until)
            packed = {file.name: len(gzip.compress(file.read_bytes(), 9)) for file in out.iterdir() if file.is_file()}
            results[name]["wasm"] = f"{packed['index.wasm'] / 1e6:.2f} MB"
            results[name]["all"] = f"{sum(packed.values()) / 1e6:.2f} MB"
            # The two builds name the same source file differently: ./core/x.cpp and core/x.cpp.
            results[name]["errors"] = [error.replace("(./", "(") for error in results[name]["errors"]]
            if picture := results[name].pop("picture", None):
                pictures.mkdir(parents=True, exist_ok=True)
                (pictures / f"{name.replace(' ', '_')}.png").write_bytes(base64.b64decode(picture[0].split(",")[1]))
                small[name] = picture[1]
            time.sleep(1)

    official, slim, again = results["official"], results["slim"], results.pop("official again")
    print(f"\n{'':18}{'official':>12}{'slim':>12}")
    for label, key in (("engine, gzip", "wasm"), ("whole game, gzip", "all"), ("first picture, ms", "start_ms"), ("frames a second", "fps"),
                       ("work a frame, ms", "frame_ms"), ("sounds started", "sounds"), ("errors", "errors")):
        values = [len(r[key]) if isinstance(r.get(key), list) else r.get(key, "-") for r in (official, slim)]
        print(f"{label:18}{values[0]:>12}{values[1]:>12}")
    new = [e for e in dict.fromkeys(slim["errors"]) if e not in official["errors"] + again["errors"]]
    # Numbers such as loading times differ from run to run.
    said = {re.sub(r"\d+", "0", line) for line in slim["log"]}
    missing = [line for line in dict.fromkeys(official["log"]) if re.sub(r"\d+", "0", line) not in said
               and not line.startswith(("Godot Engine", "OpenGL API", "Build configuration"))]
    for line in new:
        print(f"\nOnly with the slim engine: {line}")
    if until:
        for name, result in results.items():
            print(f"\nThe game's last word on the {name} engine: " + next((x for x in result["log"] if until in x), "nothing"))
        missing = [line for line in missing if until not in line]
    for line in missing:
        print(f"\nPrinted only with the official engine: {line}")
    pictures.mkdir(parents=True, exist_ok=True)
    (pictures / ".gdignore").touch()  # inside a project, Godot would import the pictures
    ok, look = bool(slim["started"]) and not new, False
    if "official" in small:
        changed = difference(small["official"], small["slim"]) if "slim" in small else 100.0
        usual = difference(small["official"], small["official again"]) if "official again" in small else 0.0
        print(f"\nThe slim engine's picture differs in {changed:.1f}% of the screen. Two runs of the official engine differ in {usual:.1f}%.\nPictures: {pictures}")
        if changed > 2 * usual + 0.3:
            look = True
    if until and not any(until in line for line in slim["log"]):
        print(f'\nThe slim engine never printed "{until}".')
        ok = False
    if not official.get("fps"):
        raise TestError("The game stood still on the official engine too, so this run proves nothing. Is the browser pausing the page?")
    if not slim.get("fps"):
        print("\nThe slim engine stopped running.")
        ok = False
    if official["sounds"] and not slim["sounds"]:
        print("\nThe slim engine played no sound.")
        ok = False
    if not ok:
        print("\nFAIL: this engine is missing something the game uses. Name it with --keep and build again.")
        return 1
    if look:
        print("\nLOOK: no new errors, but the pictures differ more than usual. Open them. Missing text or objects are a real failure. "
              "A game with random events can simply have gone another way: run the test again.")
        return 2
    print("\nPASS: no new errors, and it looks the same.")
    return 0
