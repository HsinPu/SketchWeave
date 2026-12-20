# Example pack: "Who is Elon Musk" — 30 s, vertical, 5 scenes

The pack behind `demo.mp4`: five 9:16 scenes, five cues, **one sentence = one scene**, with
450 ms page-flip transitions and no dead air. Scene 1 is a real-person sketch made from a
licensed photo with `photo2lineart.py`; scenes 2–5 are AI illustrations (preset A, COMPACT
fill-frame prompt). **`demo.mp4` is silent — video only, no audio stream** (the narration
voice used in the published cut was a private clone and is not shipped here).

| scene | image | elements | cue |
|---|---|---|---|
| 01 | photo → ink sketch (`photo2lineart.py`) | musk | 1 |
| 02 | AI: rocket | rocket | 2 |
| 03 | AI: robot + rising chart | robot, value | 3 |
| 04 | top half of an AI satellite/money illustration | satellite | 4 |
| 05 | bottom half of the same illustration | crown | 5 |

`final.srt` holds all five cues (global timing); each `scene-0X.srt` is shifted to that
scene's local time.

## Reproduce

```bash
PY=skill/.venv/Scripts/python.exe

# (optional) rebuild scene-01 from the photo — needs the source photo (see CREDITS.md)
$PY skill/scripts/photo2lineart.py photo.jpg scene-01.png \
    --block 51 --detail 14 --fill 0.25 --outline 5 --box-out scene-01.box.json

# render each scene (hand-timed cuts: --no-sync keeps startMs/durationMs, --hold-ms 50
# stops the subtitle floor from stretching a scene past its cut)
for s in scene-01 scene-02 scene-03 scene-04 scene-05; do
  $PY skill/scripts/render.py examples/musk-30s/$s.png \
      examples/musk-30s/$s.annotation.json work-$s.mp4 \
      --size 9:16 --long-edge 1280 --fps 30 --srt examples/musk-30s/$s.srt \
      --no-sync --hold-ms 50
done

# merge with page-flip transitions, then scan for dead air
$PY skill/scripts/merge.py --inputs work-scene-01.mp4 work-scene-02.mp4 work-scene-03.mp4 \
    work-scene-04.mp4 work-scene-05.mp4 --output demo_out.mp4
$PY skill/scripts/checkpauses.py demo_out.mp4        # → [ok] 沒有非預期停頓
```

## Notes

- **One sentence = one scene**: scenes 04 and 05 are two crops of one AI illustration
  (satellite above, money bag with crown below). Stacking both in one page left a ~0.6 s
  dead beat while the second element waited for its sentence — splitting them and letting
  `merge.py` flip the page removed it (see "一幕一句" in `skill/SKILL.md`).
- Each scene's `sceneDurationMs` equals the gap to the next cut; element `durationMs` runs
  to the end of its sentence (+120 ms because drawing starts 120 ms early).
- Scenes 02–05 use `accent: underline` only (no circles).
- `scene-01.png` is a **derivative of a CC BY 2.0 photo** — attribution is in `CREDITS.md`.
