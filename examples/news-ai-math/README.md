# Example pack: AI rewrites mathematics (30 s, vertical)

Three ready-to-run scenes from the trending topic "Science's 2026 Breakthrough of the Year"
(AI transforms math). Illustrations were generated with `image_generate` (MiniMax image-01,
9:16), cropped to content and annotated with `autoregion.py`; timing was aligned to the SRT.

```
scene-01.png   chalkboard + robot          (2 elements, accents: underline / circle)
scene-01.annotation.json
scene-01.srt   local subtitles for scene 1
scene-02.png   dot spiral + fluid flow      (2 elements, accents: circle / underline)
scene-02.annotation.json
scene-02.srt
scene-03.png   magnifier + check + warning  (1 element, accent: circle)
scene-03.annotation.json
scene-03.srt
final.srt      full 5-cue SRT (global timing)
script.md      the 5-line narration script
```

Re-render (from the repo root; no audio included — bring your own narration or leave it out):

```bash
PY=skill/.venv/Scripts/python.exe
for s in scene-01 scene-02 scene-03; do
  $PY skill/scripts/render.py examples/news-ai-math/$s.png \
      examples/news-ai-math/$s.annotation.json work-$s.mp4 \
      --size 9:16 --long-edge 1280 --fps 30 --srt examples/news-ai-math/$s.srt --no-sync
done
$PY skill/scripts/merge.py --inputs work-scene-01.mp4 work-scene-02.mp4 work-scene-03.mp4 --output out.mp4
```

Each scene's `sceneDurationMs` already includes the hold before the next scene
(1.0–1.3 s), so the merged file runs ~29.5 s without audio.

Notes

- The annotation `subtitle` strings are the full narration lines; `--no-sync` keeps the
  hand-timed `startMs` / `durationMs` from the example (scene 2's dots element has no ink
  strokes — the renderer skips the ink phase and blooms it through the noise field).
- `accent` values here use `underline` and `circle` (the third option, `highlight`, works
  the same way — see `skill/SKILL.md`).
