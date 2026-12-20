# AGENTS.md — SketchWeave

This repo ships one Hermes-style agent skill for making whiteboard hand-drawing
animations. Everything an agent needs to *do the job* is in `skill/SKILL.md`.

## Read first

1. `skill/SKILL.md` — the workflow (storyboard → line art → auto regions → preview
   console → render → merge) and the hard rules.
2. `skill/scripts/` — runnable CLIs. Paths below are relative to this repo root.

## Paths & commands

```bash
python skill/scripts/prepare_env.py --check     # probe
python skill/scripts/prepare_env.py             # creates skill/.venv; last line ENV_PY=<path>
skill/.venv/Scripts/python.exe skill/scripts/srtkit.py subs.srt --target-sec 30
skill/.venv/Scripts/python.exe skill/scripts/autoregion.py img.png --out img.annotation.json --preview img-check.png
skill/.venv/Scripts/python.exe skill/scripts/render.py img.png img.annotation.json out.mp4 --size 9:16 --long-edge 1280 --srt subs.srt --audio voice.m4a
skill/.venv/Scripts/python.exe skill/scripts/merge.py --inputs a.mp4 b.mp4 --output final.mp4
skill/.venv/Scripts/python.exe -m unittest discover -s tests -v
```

On macOS/Linux the interpreter is `skill/.venv/bin/python`.

## Rules of the road

- Every workflow step ends with a STOP: show the result (plan / line art / check
  image / console / frames) and wait for an explicit confirmation before continuing.
- `annotation.json`: integer pixels in the image's own coordinate space; `sequence`
  follows the subtitle narrative, not geometry.
- Preview console is `skill/assets/preview.html` — Chrome/Edge can write the JSON
  back to disk (File System Access API); other browsers download it.
- Subtitle timing: element `subtitle` text is matched against SRT cues when `--srt`
  is passed; the element starts 120 ms before its cue.
- Do not commit `.venv/`, `__pycache__/`, or raw `*.raw.mp4`.

## Versioning

`skill/SKILL.md` frontmatter `version` is the source of truth for the skill version;
bump it with the README "What changed" sections.
