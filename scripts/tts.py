"""Gemini TTS with automatic key rotation. Python standard library only.

Keys are loaded at runtime only and are never printed or logged.
Key order (first found first, duplicates and empty slots dropped):
  1. GEMINI_API_KEY in the environment
  2. GEMINI_KEY_1..N in the environment
  3. ~/.aivo/.env (made by "setup"), or the files in GEMINI_KEYS_FILE ("path1;path2")
On a daily-quota 429 or a rejected key the script moves to the next key at once.
On a per-minute 429 it waits the "retry in Ns" the API gives, then tries the same key again.
Keys that hit the daily quota are noted until the next day in <temp>/aivo_state.json, as a short
one-way fingerprint (never the key itself). The note only decides the order: noted keys are tried
last, never skipped, because Google can free quota before the note expires. A key that works again
loses its note. "No key left" is only reported after Google refused every key in this run.

usage:
  python tts.py setup                                      # make the key file (6 slots) and open it
  python tts.py check                                      # which keys work (no TTS quota used)
  python tts.py say --voice Fenrir --text "..." --out a.wav [--style "..."] [--model ...]
  python tts.py batch --voice Charon --segments seg.json --outdir voice/ [--only a,b] [--skip-existing]
     seg.json = [{"id": "a", "text": "...", "style": "optional per-segment style"}, ...]
"""
import argparse
import base64
import datetime
import hashlib
import http.client
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"
MODEL = "gemini-3.8-flash-tts"
KEY_FILE = pathlib.Path.home() / ".aivo" / ".env"
SLOTS = 6
KEY_TEMPLATE = """# Gemini API keys for the aivo skill. Paste one key after each "=", then save.
# Get a key: https://aistudio.google.com/api-keys
# One key is enough. Leave unused slots empty, or add GEMINI_KEY_7, GEMINI_KEY_8, ...
# Keep this file private: never share it, commit it, or paste a key in a chat.
""" + "".join(f"GEMINI_KEY_{n}=\n" for n in range(1, SLOTS + 1))
STATE = pathlib.Path(tempfile.gettempdir()) / "aivo_state.json"


class AllKeysExhausted(SystemExit):
    pass


def _parse_env_file(path):
    out = []
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8-sig")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, val = line.split("=", 1)
        name = name.strip().removeprefix("export ").strip()
        if re.fullmatch(r"GEMINI_(API_KEY|KEY_\d+)", name):
            val = val.strip().strip('"').strip("'")
            if val:
                out.append((name, val))
    return out


def load_keys():
    found = []
    if os.environ.get("GEMINI_API_KEY", "").strip():
        found.append(("env:GEMINI_API_KEY", os.environ["GEMINI_API_KEY"].strip()))
    for name in sorted((n for n in os.environ if re.fullmatch(r"GEMINI_KEY_\d+", n)),
                       key=lambda n: int(n.rsplit("_", 1)[1])):
        if os.environ[name].strip():
            found.append(("env:" + name, os.environ[name].strip()))
    files = os.environ.get("GEMINI_KEYS_FILE")
    for f in (files.split(";") if files else [KEY_FILE]):
        for name, val in _parse_env_file(f):
            found.append((f"{pathlib.Path(f).parent.name}/{pathlib.Path(f).name}:{name}", val))
    seen, keys = set(), []
    for name, val in found:
        if val not in seen:
            seen.add(val)
            keys.append((name, val))
    if not keys:
        sys.exit(f"no Gemini key found. Run: python \"{pathlib.Path(__file__).resolve()}\" setup")
    return keys


def _today():
    # Gemini daily quota resets at midnight Pacific time (UTC-8, or UTC-7 in US daylight saving time)
    now = datetime.datetime.now(datetime.timezone.utc)

    def sunday(month, nth, hour):
        first = datetime.datetime(now.year, month, 1, hour, tzinfo=datetime.timezone.utc)
        return first + datetime.timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))

    dst = sunday(3, 2, 10) <= now < sunday(11, 1, 9)
    return (now - datetime.timedelta(hours=7 if dst else 8)).date().isoformat()


def _fingerprint(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _load_state():
    try:
        s = json.loads(STATE.read_text(encoding="utf-8"))
        if s.get("day") == _today():
            return s
    except (OSError, ValueError):
        pass
    return {"day": _today(), "spent": {}}


def _unmark_spent(key, model):
    name = _fingerprint(key)
    s = _load_state()
    if name in s["spent"].get(model, []):
        s["spent"][model].remove(name)
        s.get("seen", {}).get(model, {}).pop(name, None)
        STATE.write_text(json.dumps(s), encoding="utf-8")


def _mark_spent(key, model, quota=""):
    name = _fingerprint(key)
    s = _load_state()
    s.setdefault("seen", {}).setdefault(model, {})[name] = {
        "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "quota": quota}
    s["spent"].setdefault(model, [])
    if name not in s["spent"][model]:
        s["spent"][model].append(name)
    STATE.write_text(json.dumps(s), encoding="utf-8")


def pcm_to_wav(pcm, rate=24000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


class Rotator:
    def __init__(self, model):
        self.model = model
        spent = _load_state()["spent"].get(model, [])
        # noted keys go last but are still tried: the note may be out of date
        self.keys = sorted(load_keys(), key=lambda k: _fingerprint(k[1]) in spent)
        self.dead = {}
        self.i = 0
        if _fingerprint(self.keys[0][1]) in spent:
            print(f"  every key was noted as full for {model} earlier; asking Google again", flush=True)

    def current(self):
        return self.keys[self.i]

    def next(self, reason):
        name = self.keys[self.i][0]
        self.dead[name] = reason
        alive = [j for j, k in enumerate(self.keys) if k[0] not in self.dead]
        if not alive:
            raise AllKeysExhausted(f"no key left for {self.model}, Google refused all {len(self.keys)} just now: "
                                   + "; ".join(f"{n}: {r}" for n, r in self.dead.items()))
        self.i = alive[0]
        print(f"  {name}: {reason} -> switching to {self.keys[self.i][0]}", flush=True)

    def synth(self, text, voice, style=None):
        content = {"type": "text", "text": text}
        if style:
            content["annotations"] = [{"type": "speech_metadata", "style": style}]
        body = json.dumps({
            "model": self.model,
            "input": [{"type": "user_input", "content": [content]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice}]},
        }).encode("utf-8")
        minute_waits = retries = 0
        while True:
            name, key = self.current()
            req = urllib.request.Request(ENDPOINT, data=body, method="POST",
                                         headers={"x-goog-api-key": key, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=240) as resp:
                    data = json.loads(resp.read())
                _unmark_spent(key, self.model)
                break
            except urllib.error.HTTPError as e:
                msg = e.read().decode("utf-8", "replace")
                if e.code == 429:
                    if re.search(r"per ?day|PerDay|daily", msg, re.I):
                        _mark_spent(key, self.model, ",".join(sorted(set(re.findall(r'"quotaId":\s*"([^"]+)"', msg)))))
                        self.next("daily quota used up")
                        minute_waits = 0
                        continue
                    if minute_waits >= 3:
                        self.next("still rate limited after 3 waits")
                        minute_waits = 0
                        continue
                    m = re.search(r"retry in (\d+(?:\.\d+)?)s", msg)
                    wait = float(m.group(1)) + 2 if m else 21
                    minute_waits += 1
                    print(f"  {name}: per-minute limit, waiting {wait:.0f}s", flush=True)
                    time.sleep(wait)
                    continue
                if e.code in (401, 403) or (e.code == 400 and re.search(r"API[ _]key", msg, re.I)):
                    self.next(f"rejected (HTTP {e.code})")
                    continue
                if e.code in (500, 502, 503, 504) and retries < 5:
                    retries += 1
                    print(f"  HTTP {e.code}, retrying in {10 * retries}s", flush=True)
                    time.sleep(10 * retries)
                    continue
                sys.exit(f"HTTP {e.code}: {msg[:400]}")
            except (OSError, http.client.HTTPException) as e:
                if retries >= 5:
                    sys.exit(f"network error: {e}")
                retries += 1
                print(f"  network error ({type(e).__name__}), retrying in 10s", flush=True)
                time.sleep(10)
        audio = None
        for step in data.get("steps", []):
            if step.get("type") == "model_output":
                for c in step.get("content", []):
                    if c.get("type") == "audio":
                        audio = c.get("data")
        if audio is None:
            sys.exit("no audio in response: " + json.dumps(data)[:400])
        raw = base64.b64decode(audio)
        # 3.8 models return a WAV; older preview models return headerless 24 kHz PCM
        return raw if raw[:4] == b"RIFF" else pcm_to_wav(raw)


def _write_wav(path, wav):
    # write to a side file first, so a crash never leaves a half file that --skip-existing would trust
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(wav)
    os.replace(tmp, path)


def cmd_setup(a):
    if KEY_FILE.exists():
        print("key file already exists, left as it is:", KEY_FILE)
    else:
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(KEY_TEMPLATE)
        print(f"made a key file with {SLOTS} slots:", KEY_FILE)
    if not a.no_open:
        if sys.platform == "win32":
            cmd = ["notepad.exe", str(KEY_FILE)]
        elif sys.platform == "darwin":
            cmd = ["open", "-t", str(KEY_FILE)]
        else:
            cmd = ["xdg-open", str(KEY_FILE)]
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print("opened it in a text editor")
        else:
            print("could not open an editor, open the file above yourself")
    print("paste the keys, save, then run: check")


def cmd_check(_a):
    state = _load_state()
    spent, seen = state["spent"], state.get("seen", {})
    for name, key in load_keys():
        try:
            req = urllib.request.Request(MODELS_URL, headers={"x-goog-api-key": key})
            with urllib.request.urlopen(req, timeout=20) as r:
                n = sum("tts" in m["name"] for m in json.load(r).get("models", []))
            fp = _fingerprint(key)
            used = [m + (f" at {seen[m][fp]['at']}" if fp in seen.get(m, {}) else "")
                    for m, names in spent.items() if fp in names]
            print(f"{name}: OK, {n} TTS models" + (f" | noted as full earlier: {', '.join(used)}" if used else ""))
        except urllib.error.HTTPError as e:
            print(f"{name}: HTTP {e.code} (not usable)")
        except Exception as e:
            print(f"{name}: {type(e).__name__}")
    if any(spent.values()):
        print("note: 'noted as full' is a local record, not a live answer. say and batch still try those keys.")


def cmd_say(a):
    r = Rotator(a.model)
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    _write_wav(out, r.synth(a.text, a.voice, a.style))
    print("wrote", out)


def cmd_batch(a):
    segs = json.loads(pathlib.Path(a.segments).read_text(encoding="utf-8-sig"))
    if a.only:
        keep = set(a.only.split(","))
        segs = [s for s in segs if str(s["id"]) in keep]
    outdir = pathlib.Path(a.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    if a.skip_existing:
        segs = [s for s in segs if not (outdir / f"{s['id']}.wav").exists()]
    if not segs:
        print("nothing to record")
        return
    r = Rotator(a.model)
    for s in segs:
        wav = r.synth(s["text"], a.voice, s.get("style", a.style))
        _write_wav(outdir / f"{s['id']}.wav", wav)
        print("wrote", outdir / f"{s['id']}.wav", len(wav), "bytes", flush=True)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup").add_argument("--no-open", action="store_true", help="only make the file")
    sub.add_parser("check")
    for name in ("say", "batch"):
        p = sub.add_parser(name)
        p.add_argument("--voice", required=True)
        p.add_argument("--style")
        p.add_argument("--model", default=MODEL)
        if name == "say":
            p.add_argument("--text", required=True)
            p.add_argument("--out", required=True)
        else:
            p.add_argument("--segments", required=True)
            p.add_argument("--outdir", required=True)
            p.add_argument("--only")
            p.add_argument("--skip-existing", action="store_true")
    a = ap.parse_args()
    {"setup": cmd_setup, "check": cmd_check, "say": cmd_say, "batch": cmd_batch}[a.cmd](a)


if __name__ == "__main__":
    main()
