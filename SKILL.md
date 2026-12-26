---
name: aivo
description: Make Thai (or any language) voice-over with Gemini TTS, switching between the user's own Gemini API keys when one hits its daily quota. Use for narration, voiceover, text-to-speech, a voice sample or re-recording a script ("อัดเสียง", "พากย์เสียง", "สร้างเสียงพากย์", "เสียงบรรยาย", "เสียง AI", "TTS"), to set up or change Gemini keys ("ใส่คีย์", "เปลี่ยนคีย์", "โควต้าเต็ม"), or to see which keys still work. Also use right after this skill is installed, to set up the keys.
---

# aivo: voice-over with automatic key rotation

`scripts/tts.py` in this skill's folder calls Gemini TTS and writes WAV files. It needs Python 3.9+ and nothing else.

## First run: set up the keys

Do this right after installing the skill, and whenever a command says `no Gemini key found`.

1. Run `setup`. It makes `~/.aivo/.env` with 6 empty slots (`GEMINI_KEY_1=` to `GEMINI_KEY_6=`) and opens it in a text editor. An existing file is only opened, never overwritten.
2. Tell the user, in their language: get a key at https://aistudio.google.com/api-keys, paste one key after each `=`, save, and say when it is done. One key is enough; empty slots are fine.
3. Stop and wait for the user.
4. Run `check` and report which slots work, by name.

If no editor opens (a remote or headless machine), give the user the path that `setup` printed.

## Key rules

- Never ask for a key in chat. If the user pastes one anyway, don't repeat it; suggest replacing that key and point to the file.
- Never read, print or search the key file yourself. `check` tells you all you need.
- Never put a key in a project file, a log or a commit.
- To add or change keys, run `setup` again. More than 6 is fine: `GEMINI_KEY_7=` and so on.

## Commands

Use the full path of `scripts/tts.py` in this skill's folder (`python3` on macOS and Linux).

```
python <skill>/scripts/tts.py setup
python <skill>/scripts/tts.py check
python <skill>/scripts/tts.py say   --voice Fenrir --style "..." --text "สวัสดีครับ" --out out/hello.wav
python <skill>/scripts/tts.py batch --voice Charon --style "..." --segments seg.json --outdir voice/ --skip-existing
```

- `check` lists each key by name. It uses no TTS quota, and it cannot tell how much quota is left. "Noted as full earlier" is a local record, not a live answer.
- `seg.json` is `[{"id": "a", "text": "...", "style": "optional"}, ...]`, one WAV per id. `--only a,c` records only those ids. `--skip-existing` leaves finished parts alone, so a re-run after a failure spends no extra calls.
- Output is normally 24 kHz mono WAV.
- After recording, check that each file exists and has a sensible length, then let the user listen before recording a long script in the same voice.

## When something fails

- **Daily quota used up, or key rejected:** the script moves to the next key itself. Don't wait for the reset while another key works.
- **Per-minute limit:** it waits as long as the API asks, then retries.
- **Is the quota really full?** Only say so after `say` or `batch` ended with `no key left`, which means Google just refused every key. Never say it, or pause a job until the reset time, from `check` or the local record alone. Keys noted as full are tried last, not skipped, since Google can free quota early.
- **Every key used up:** tell the user. Daily quota normally resets at midnight Pacific time (15:00 in Thailand, 14:00 during US daylight saving time). They can wait, add a key, or try `--model gemini-2.5-flash-preview-tts`, which has its own quota. Don't pass `--style` with that model (older models can reject it with HTTP 400); put the direction in the text: `Read this aloud as ...:` and then the script.
- **HTTP 400:** the request is wrong, usually the voice or model name. Changing keys won't help.

Gemini quota belongs to the Google Cloud project, so several keys from one project share one quota.

## Models

- `gemini-3.8-flash-tts` is the default and follows `--style` well.
- `gemini-3.8-flash-lite-tts` is a lighter alternative.

Free-tier limits are small and can change. Send a long script in a few big chunks, not one call per line.

## Voices to start from

| Use | Voice | Style |
|---|---|---|
| Short stories, clips | Fenrir | `Thai storyteller narrating a short video: one steady, even tone throughout, speaking fast but every word clear, no dramatic swings, almost no pauses between sentences` |
| History, documentary | Charon | `Thai documentary narrator telling a true history story: calm, low and serious, measured pace, clear words, gentle weight on names and dates, short natural pauses between sentences` |
| Knowledge, science | Sadaltager | `Thai science documentary narrator: curious and knowledgeable, clear and bright, medium-fast pace, sounds like explaining a fascinating fact to a friend` |

If the voice must fit a length, rewrite the script or re-record it. Time-stretching sounds unnatural.

## From Python

```python
import sys; sys.path.insert(0, "<skill>/scripts")
from tts import Rotator
wav_bytes = Rotator("gemini-3.8-flash-tts").synth("ข้อความ", "Fenrir", style="...")
```
