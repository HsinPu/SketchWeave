[English](README.md) | **繁體中文**

# SketchWeave

給 AI agent 用的白板手繪動畫 skill：**SRT 進 → 手繪動畫出。**

插圖裡每個元素會跟著它的字幕句子出場：鉛筆筆尖沿著線稿的**骨架**一筆一筆走過，接著顏色**從墨線往外暈開**。輸出是普通 MP4（直式或橫式），可選配旁白音軌與燒錄字幕。

```
SRT
 │  srtkit.py
 ▼
分鏡（每幕 25–35 秒）
 │
 ▼
圖 brief ──▶ image_generate ──▶ vision 檢查 ──(沒達預期)──▶ 重新生成
                                     │ 通過
                                     ▼
scene-01.png ──▶ autoregion.py ──▶ annotation.json（＋編號檢查圖）
                                     │
                                     ▼
                        preview.html（選用：拖框／排序／改時間）
                                     │
                                     ▼
     render.py（ink → bloom · 鏡頭 · 點綴 · 字幕 · 音軌）   每幕一次
                                     │
                                     ▼
     merge.py ──▶ final.mp4 ──▶ checkpauses.py（停頓檢查）──▶ checkvideo.py（9:16 比例）
```

## 不一樣的地方

- **自動分區**：`autoregion.py` 用「墨線密度分群」提出元素框（細長的地平線不會把不同主體黏在一起），不用再靠 LLM 目測像素座標；順序與時間仍在預覽台調整。
- **直式優先**：9:16（720×1280 / 1080×1920）是一等公民——插圖自動 fit 進紙張舞台，底部保留字幕帶。
- **自備旁白＋字幕**：`--audio voice.m4a --srt subs.srt`；字幕還會**驅動時序**（元素的 `subtitle` 對到字幕句 → 自動對齊該句，−120ms 起畫）。**skill 不生成配音**，只把現成音檔混進成片（不給 `--audio` 也能單獨燒字幕）。
- **暈染上色**：顏色以帶噪聲的距離場從墨線往外擴散（`--fill bloom`），或由上而下擦過（`--fill wipe`）。
- **程式化鉛筆**：筆尖素材由程式生成（沒有真人手照片、沒有品牌字樣、不夾帶圖片檔），並會隨筆畫方向傾斜。
- **鏡頭推近**：每個元素有自己的鏡頭——緩動推到元素的框（`--camera-zoom` 上限 1.45）、作畫時慢慢再推近、結尾拉回全景（`--camera off` 可關）。
- **收尾點綴（選用）**：元素加 `"accent": "underline" | "highlight" | "circle"`，上色後補一筆手繪底線／螢光筆／圈圈——**預設關**，要開用 `--accents`（`--no-circles` 只拿掉圈圈）。
- **自己的渲染器**：骨架化、筆畫追蹤、筆畫排序（最近端點貪婪＋可反轉）、遮罩不變量、H.264/PyAV、ffmpeg 混音。
- **有測試**：`python -m unittest discover -s tests`（19 個測試：SRT、schema、遮罩不變量、鏡頭、點綴、線稿模式、渲染冒煙、自動分區、照片轉線稿、停頓掃描、合併轉場）。

本 repo 是獨立、原創的實作：自動分區、直式、字幕音軌、暈染上色都在同一條流程裡。

## 倉庫結構

```
SketchWeave/
├─ skill/                       ← 把這個資料夾複製到 agent 的 skills 目錄
│  ├─ SKILL.md                  ← agent 照著做的工作流
│  ├─ references/image-prompts.md ← 生圖提示詞模板 + 檢查清單
│  ├─ references/real-people-photos.md ← 真實人物：授權照片 → 手繪稿
│  ├─ assets/preview.html       ← 本機預覽台（不用 server）
│  └─ scripts/
│     ├─ wb_common.py           ← schema、排程、紙張、尺寸
│     ├─ wb_strokes.py          ← 墨線遮罩 → 骨架 → 筆畫 → 排序
│     ├─ wb_pen.py              ← 程式化鉛筆
│     ├─ wb_subs.py             ← SRT 解析、字幕條繪製
│     ├─ wb_render.py           ← 渲染核心（起筆 → 上色 → 停留）
│     ├─ render.py              ← CLI：圖 + 標註 → MP4
│     ├─ autoregion.py          ← CLI：自動元素框 + 檢查圖
│     ├─ srtkit.py              ← CLI：SRT 解析 + 分鏡
│     ├─ merge.py               ← CLI：多幕合併（翻頁轉場）
│     ├─ photo2lineart.py       ← CLI：授權照片 → 紙底＋墨線＋淡彩手繪稿
│     ├─ checkpauses.py         ← CLI：掃成片有沒有停頓（畫面靜止段）
│     ├─ checkvideo.py          ← CLI：出片檢查（尺寸、SAR/DAR 比例、fps、音軌）
│     ├─ plan_scenes.py         ← CLI：final.srt → 每幕 srt＋annotation＋切點（節奏內建）
│     └─ prepare_env.py         ← .venv 安裝
├─ examples/                    ← 現成可跑的範例包 + demo.mp4（30 秒直式）
│  └─ musk-30s/                 ← 5 幕：照片手繪稿＋AI 插圖、標註、SRT、CREDITS
├─ tests/test_core.py
├─ AGENTS.md / adapters         ← 各家 agent 入口檔
└─ LICENSE (MIT)
```

## 安裝

```bash
git clone https://github.com/HsinPu/SketchWeave.git
cp -r SketchWeave/skill ~/.hermes/skills/creative/sketch-whiteboard
# Windows：%LOCALAPPDATA%\hermes\skills\creative\sketch-whiteboard
python SketchWeave/skill/scripts/prepare_env.py      # 建 skill/.venv，末行印 ENV_PY=...
```

相依：`opencv-python`、`numpy`、`Pillow`、`av`。有 `ffmpeg` 就用它（H.264＋混音），沒有就退回 PyAV 編碼（混音需要 ffmpeg）。

## 快速開始

```bash
PY=skill/.venv/Scripts/python.exe          # prepare_env.py 印出的 ENV_PY

# 1) SRT → 分鏡
$PY skill/scripts/srtkit.py subs.srt --target-sec 30 --min-sec 25 --max-sec 35

# 2) 自動分區（同時輸出編號檢查圖）
$PY skill/scripts/autoregion.py scene-01.png --out scene-01.annotation.json \
    --preview scene-01-check.png --duration-ms 9000 --max-elements 6

# 3) 可選：開預覽台調整
#    Chrome/Edge 開 skill/assets/preview.html → 打開資料夾 → 拖框/排序/儲存

# 4) 渲染直式短片（自備旁白音檔＋字幕）
$PY skill/scripts/render.py scene-01.png scene-01.annotation.json scene-01.mp4 \
    --size 9:16 --long-edge 1280 --fps 30 --srt subs.srt --audio voice.m4a

# 5) 多幕合併
$PY skill/scripts/merge.py --inputs s1.mp4 s2.mp4 --output final.mp4
```

`render.py` 最後一行固定印 `OUTPUT=<路徑>`。

## 標註格式（`sketch-whiteboard/1`）

```json
{
  "schema": "sketch-whiteboard/1",
  "sceneId": "scene-01",
  "canvas": {"width": 1672, "height": 941},
  "sceneDurationMs": 9000,
  "elements": [
    {
      "id": "el-01", "label": "猴子山與小猴", "sequence": 1,
      "subtitle": "猴子山上，小猴子坐在山頂，手裡拿著香蕉。",
      "region": {"x": 0, "y": 107, "width": 727, "height": 605},
      "startMs": 0, "durationMs": 3000,
      "protect": []
    }
  ]
}
```

- `canvas` 必須等於圖片尺寸；`region`、`protect` 是該座標系的整數像素。
- `sequence` = 敘事順序（場景 → 主體 → 動作 → 結果），1..N。
- **允許遮罩** = `region` − 後續元素的 `region` − `protect`；未輪到的元素不會提前露線。
- `subtitle` = 該元素對應的 SRT 原文；加 `--srt` 時時序會吸附到那句字幕。

## 渲染選項（節錄）

- `--size auto|9:16|16:9|1:1|720x1280`（預設 auto）、`--long-edge 1080`
- `--fps 30`、`--ink-ratio 0.62`、`--ink-block auto`／`--ink-c auto`（自動：墨線覆蓋 <10% 用 21/6，其餘 15/10）
- `--fill bloom|wipe`（預設 bloom：由墨線暈開；wipe：由上而下）
- `--paper auto`（預設取樣插圖四角背景色）或 `#RRGGBB`
- `--no-pen`、`--pen-scale 1.0`
- `--camera focus|off`（預設 focus）、`--camera-zoom 1.45`、`--camera-ease 450`、`--camera-drift 1.04`、`--accents`（開收尾點綴；預設關）
- `--ink-only`（只畫線稿、不上色）、`--line-pause 0`（每個元素線稿畫完後、上色前停頓 ms）
- `--srt`、`--no-subs`、`--sub-pos bottom|top`、`--sub-scale 1.0`、`--sub-font`
- `--audio`（總長自動對齊音檔）、`--crf 20`

## 測試

```bash
skill/.venv/Scripts/python.exe -m unittest discover -s tests -v
```

## 授權

MIT © 2026 HsinPu, Hermes Agent。程式、素材與渲染邏輯皆為原創。

## 版本紀錄

- **v0.14.2** — 文件寫明 `plan_scenes.py` 的預設：`--finish-early 1.0`（提早 1 秒畫完）、`--lead-cut 0.05`、`--start-early 100`、`--tail-pad 0.6` 都內建，不用下旗標。
- **v0.14.1** — SKILL.md 新增「**固定要給的參數**」表（`render.py` 的 `--size --long-edge --fps --srt`、`merge.py` 的 `--inputs --output`、`checkpauses.py` 的 `--cuts`、`checkvideo.py` 的 `--expect`、`plan_scenes.py` 的 srt/`--work-dir`/`--img-dir`/`--canvas`/`--audio`）與「自動／預設」清單。
- **v0.14.0** — 少下旗標：墨線參數改**自動**（15/10 覆蓋率 <10% → 21/6 給柔邊圖）；`plan_scenes.py` 在每幕 annotation 寫 `renderHints`（noSync、holdMs 0）→ `render.py` 不用再下 `--no-sync`／`--hold-ms`／`--ink-block`／`--ink-c`。實測零旗標重渲紙偶幕＝交付版畫面。
- **v0.13.0** — 新增 `skill/scripts/plan_scenes.py`：一句一幕，一次產出每幕 `.srt`、`.annotation.json`（影格對齊：提早 1 秒畫完、切點＝下一句 −0.05 秒）、`cuts.txt`（給 `checkpauses --cuts`）與 `manifest.json`；SKILL.md 流程第 1 步改用這支。
- **v0.12.0** — 節奏：每幕元素提早約 1 秒畫完（完整圖多停約 1.3 秒再翻頁；切點＝下一句開始 − 0.05 秒），SKILL.md「一幕一句」規則更新；`checkpauses.py` 加 `--cuts`／`--hold-max`，刻意留的收尾停頓會標 `[收尾停頓，預期]` 不算停頓。
- **v0.11.0** — 比例標記自動寫入（render／merge 都加 `setsar=1`）＋新增 `skill/scripts/checkvideo.py` 出片檢查：SAR 必須 1:1、DAR 必須等於 `--expect 9:16|16:9`（SAR 沒標時播放器會把 9:16 壓成正方形）；交付流程改成 `checkpauses.py` → `checkvideo.py`。
- **v0.10.0** — 輪廓與時間軸修正：新增 `--ink-block`／`--ink-c`（墨線自適應閾值；紙偶等柔邊風格要 `--ink-block 21 --ink-c 6`，不然墨線只抓到零星片段、成片輪廓看起來很淺）；背景色改成「連到邊界、面積最大的色塊」（被輪廓包住的淡色區域不再被換成紙底）；`--no-sync` 不再被字幕結尾拉長（可做影格精確的手動切點、多幕不漂移）；上色起始下限 8%。
- **v0.9.2** — 上色（bloom）進度改成「已覆蓋面積比例」（距離場分位數）＋起始 4% 下限：顏色一路動到最後一幀（大色塊以前會提早 0.3–0.8 秒畫完、看起來像停住）；文件補註：圖片四角是彩色紙片時 auto 紙底會變彩色 → 要明確給 `--paper`。
- **v0.9.1** — `photo2lineart.py --paper-cut`：真人照片可轉「剪紙拼貼肖像」（k 片平塗色紙片由大到小層疊，每片投影＋紙邊＋紙紋；`--k`／`--edge`／`--shadow`／`--palette` 吸色票）。SKILL.md 真實人物第 4 步、`real-people-photos.md` 第 6 節、preset C 註記同步。
- **v0.9.0** — 新增風格 **preset C：紙偶（paper puppet）**（層疊剪紙、投影、兩腳釘關節、紙紋）到 `references/image-prompts.md`，附生成範例 `references/style-samples/preset-c-paper-puppet.jpg`；實測可進管線（紙片邊緣＋投影當墨線，再暈開上色）。
- **v0.8.1** — `examples/musk-30s/demo.mp4` 改成**無聲**（移除音軌）：repo 裡的範例成片一律不帶旁白；SKILL.md 交付步驟也加註。
- **v0.8.0** — accent 收尾改成**預設關**（`--accents` 才開；使用者偏好：不要藍色圈圈、也不要紅色底線）；SKILL.md 新增**橫式（16:9）**一節（landscape 提示詞、單一主體用 `EXTREME CLOSE-UP`、直式照片不要裁 16:9 要用 `photo2lineart --size 16:9`、720p 加 `--sub-scale 1.25`），生圖與真人 reference 也補橫式註記。
- **v0.7.0** — `examples/` 全部換新：`examples/musk-30s/`（5 幕、30 秒直式範例包：照片手繪稿＋AI 插圖、標註、SRT、script、CREDITS、`demo.mp4`），示範 photo2lineart、一句一幕、翻頁轉場與停頓檢查；舊的程式 demo 與 news 範例包移除。
- **v0.6.0** — 新增 `skill/scripts/checkpauses.py`（逐幀差異掃成片，列出靜止 ≥250ms 的段落、結尾 hold 不算、`--strict` 給 CI）；SKILL.md 加兩條規則：**一句一幕**（不同句子的元素不要塞同一張圖）＋ 渲染後必跑停頓檢查。
- **v0.5.2** — 新增 `--no-circles`（只拿掉 circle 收尾、保留底線／螢光筆）。
- **v0.5.1** — `photo2lineart.py` 改用支援中文路徑的 `imread_unicode`／`imwrite_unicode`（Windows 中文資料夾原本會默默寫不出檔）。
- **v0.5.0** — 真實人物：新增 `skill/scripts/photo2lineart.py`（授權照片 → 紙底＋墨線＋淡彩，grabCut 去背、`--box-out` 給元素框）與 `skill/references/real-people-photos.md`（CC0/CC BY 圖源、署名方式、參數表、檢查清單）；SKILL.md 流程改成「真實人物走照片、不走 AI 生圖」。
- **v0.4.1** — 版面塞更滿：預設自動 trim 到插圖內容 bbox（`--no-trim` 可關）、外距 0.045→0.03、字幕帶改依實際字幕高度計算（不再是固定 20%）、新增 `--zoom`／`--margin`／`--sub-band`；生圖引導改成「構圖緊湊、填滿畫面」（拿掉 generous whitespace）。
- **v0.4.0** — `merge.py` 新增預設轉場 `flip`（翻頁，450ms）：舊頁以左緣為軸、透視擠壓＋明暗＋頁緣亮線＋投影，露出新的一頁（逐幀合成經 ffmpeg 編碼）；各幕時間軸不變。`slide/fade/wipe/smooth/circle/none` 仍可用。
- **v0.3.3** — `merge.py` 加幕間轉場：`--transition slide|fade|wipe|smooth|circle|none`（預設 `slide`：新紙從右側滑入）、`--transition-ms 400`；轉場用「上一幕尾巴墊 T＋xfade 重疊」吃回，總長與各幕時間軸不變（旁白字幕不用重算）。
- **v0.3.2** — 更新 README 流程圖到現在的管線（分鏡 → 圖 brief → 生圖 → vision 檢查回圈 → 自動分區 → 預覽台 → 渲染 → 合併）。
- **v0.3.1** — SKILL.md 新增「生圖檢查（強制）」：每張圖生完 agent 都要自己看一次、逐條核對，沒達到預期就改提示詞重生（最多 2–3 次）。
- **v0.3.0** — 新增 `--ink-only`（停在線稿）、`--line-pause MS`（線稿畫完後停頓再上色）；生圖引導改寫成 agent 完整 playbook（brief → 風格 preset → 模板 → vision 檢查 → 失敗對照表），附 preset 範例圖 `skill/references/style-samples/`。
- **v0.2.3** — 加現成範例包（`examples/news-ai-math/`：3 張 AI 插圖＋標註＋SRT）與生圖提示詞模板（`skill/references/image-prompts.md`，含檢查清單）。
- **v0.2.2** — 沒有墨線的元素（純色塊）跳過起筆段、改用噪聲場依序浮現，不再空等。
- **v0.2.1** — 重畫鉛筆素材（六角筆身三面、圓頭橡皮擦、金屬箍、柔和陰影；4× 超取樣），預設筆的尺寸略縮（`--pen-scale 0.85`）。
- **v0.2.0** — 效果更豐富：每元素鏡頭推近（`--camera focus`）、鉛筆隨方向傾斜、元素收尾點綴（`"accent": "underline" | "highlight" | "circle"`）。
- **v0.1.1** — 文件：寫清楚旁白是自備音檔（skill 只混音，不生成配音）。
- **v0.1.0** — 首發：渲染器、自動分區、SRT 分鏡、預覽台、字幕＋音軌、多幕合併、測試。
