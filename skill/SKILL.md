---
name: sketch-whiteboard
description: "把 SRT 或主題做成白板手繪動畫：自動分區、預覽台調整、可混旁白與字幕。"
version: 0.14.2
author: HsinPu, Hermes Agent
license: MIT
platforms: [windows, macos, linux]
metadata:
  hermes:
    tags: [whiteboard, animation, srt, video, sketch]
    related_skills: [narration-video-production]
---

# SketchWeave 白板手繪動畫

把一份 SRT（或一個主題）做成「筆尖沿墨線落筆 → 顏色從線條往外暈開」的白板手繪動畫。

- **輸入**：SRT 字幕（只有主題時，先寫口播稿＋SRT）、每幕一張插圖、可選旁白音檔
- **輸出**：MP4（可選：旁白音軌、燒錄字幕、多幕合併）
- **流程**：分鏡 → 線稿 → 自動分區 → 預覽台調整 → 渲染 →（多幕）合併
- **不做**：AI 生圖（用你手上的生圖工具呼叫）、上傳平台、生成配音（可接現成音檔）

## 核心概念

1. **元素（element）**：一幕拆成數個依敘事順序出場的元素，每個元素是一個矩形 `region` 加上 `startMs` / `durationMs`。
2. **允許遮罩**：元素的可畫範圍 = 自己的 `region` − 後續元素的 `region` − 自己的 `protect`。未開始的元素在成片裡完全不露線。
3. **每元素兩段**：`ink`（沿骨架筆畫連續落墨，佔 `--ink-ratio`，預設 0.62）→ `color`（`bloom`：距離場讓顏色由墨線往外暈開，進度以「已覆蓋面積比例」推進＋起始 8%，所以一路動到最後一幀；`wipe`：由上而下）。全部畫完後停留 `--hold-ms`（預設 650）。
4. **字卡與遮罩無關**：`direction` / `handPath` 這類座標在 SketchWeave 不需要，筆跡由骨架自動決定。
5. **鏡頭與點綴（豐富感）**：預設 `--camera focus`——每個元素會有自己的鏡頭（緩動推近到它的框、作畫時再慢推 1.04×、全部畫完拉回全景）。**收尾點綴（`accent`）預設關**——使用者偏好不要藍色圈圈、也不要紅色底線；要開得在 render 加 `--accents`，元素才會有 `"accent": "underline" | "highlight" | "circle"` 的手繪收尾。鉛筆會隨筆畫方向傾斜。

## 視覺規範（生線稿時寫進提示詞）
<!-- 提示詞模板與生圖檢查清單：references/image-prompts.md -->

- 暖米黃紙底（`#F5EBD7` 附近），深灰手繪墨線；紅、橙、藍只做少量點綴，其他高飽和色不用。
- 極簡手繪、乾淨背景、大量留白、主體彼此分開（利於自動分區）。
- **構圖要緊湊、填滿畫面**：主體佔滿寬度、四周只留小邊距；兩個主體之間留 ~1/4 畫面的紙縫即可（不要留大片空白邊）。引擎會自動 trim 外圍空白（`--no-trim` 可關）。
- **畫面裡不要任何文字、數字、字體、標籤**；不要 3D、寫實攝影感、複雜背景或裝飾。
- 直式片（9:16）生圖時就用 9:16 構圖；橫式片用 16:9。長邊建議 1600–2000 px。

## 生圖檢查（強制，不能跳過）

每張插圖生完（生圖工具回傳路徑後）**必須自己用視覺看那張圖一次**——不能只看提示詞或檔名就往下走。看的時候逐條回答：

1. 線深色、粗、連續？（引擎靠墨線抽骨架；細灰線會讓筆跡斷斷續續）
2. 完全沒有文字、字母、數字、標籤、偽文字？
3. 主體 2–4 個、彼此分開、中間有明顯留白？
4. 背景單一暖米黃、沒有漸層或紋理？主體沒貼邊？
5. 看得懂這一幕的核心意思（元素有動作／表情，不是散落的 icon）？

- **沒達到預期 → 照 `references/image-prompts.md` 的「失敗對照表」改 1–2 個詞重新生成，生完再重新看一次圖。**
- 同一個元素最多重生 2–3 次；3 次還不行 → 換風格 preset（A／B／C 紙偶）或換題材，並跟使用者說明。
- 通過才進入下一步（自動分區／展示給使用者確認）。
- 若 `autoregion.py` 只切出 1 個框、或墨線太少 → 先懷疑是圖（主體黏在一起／線太淡），回去重生，不要硬改區框。

## 橫式（16:9）

- 尺寸：`--size 16:9 --long-edge 1280`（720p）或 `1920`（1080p）。720p 字幕偏小 → 加 `--sub-scale 1.25`。
- 生圖：用 `aspect_ratio=landscape`，提示詞的 `vertical` 改 `horizontal`、`COMPACT WIDE composition that fills the whole frame edge to edge`；兩個元素就寫 **LEFT cluster / RIGHT cluster**（橫式左右分欄比上下堆疊好）。
- **單一主體在橫式常被畫得很小**（四周一堆紙）→ 提示詞加 `EXTREME CLOSE-UP: ... fills almost the entire frame, cropped at the edges`（實測火箭、衛星才填得滿）。
- **直式照片不要硬裁成 16:9 橫幅**（`--crop` 成 16:9 只會剩眼到下巴，整顆頭不見）→ 直接 `photo2lineart.py 照片 輸出.png --size 16:9 --band 0.14`（整張照片去背、保留整顆頭）。代價：頭是直向的，左右會留白（頭高可頂滿 ~82%）；要填滿就把頭跟另一個元素放同一頁（左頭、右火箭，兩句放同一幕），或縮小 `--band`。
- 橫式字幕帶比直式矮：元素的 `region` 下緣或 accent 若貼到字幕，把框下緣往上收一點。

## 真實人物：照片 → 手繪稿（`photo2lineart.py`）

畫面裡有**真實的公眾人物**時，不要叫 AI 生圖（不會像）；去抓授權照片再轉手繪稿。詳見 `references/real-people-photos.md`。

1. 找圖：**只挑 CC0／PD／CC BY／CC BY-SA**（Wikimedia Commons、SpaceX 官方 Flickr＝CC0、NASA＝PD）；**不要** Getty／Reuters／新聞站／社群截圖。CC BY 要署名；CC BY-SA 要署名＋衍生同授權。來源與授權寫進影片說明或 `CREDITS.md`。
2. 轉檔：
   ```bash
   <ENV_PY> skill/scripts/photo2lineart.py 照片.jpg 手繪稿.png \
       --size 9:16 --long-edge 1280 --fill 0.45 --box-out 手繪稿.box.json
   ```
   輸出＝紙底＋墨線＋淡彩；`--box-out` 的 `box` 直接當元素 `region`（不用再 autoregion）。
3. 一樣要**自己用視覺看一次**（像不像本人、背景乾不乾淨、五官有沒有被吃掉）；不像就調參數（`--block/--detail/--fill`）或換照片，再跑 `render.py`。
4. 要**紙偶風（preset C）**：同一支腳本加 `--paper-cut`（k 片平塗色紙片層疊＋投影＋紙邊＋紙紋；`--k 4–6`、`--palette "#EFE0C4,#EBC9A6,#D9A47F,#8A5A3C,#3A3330"` 把顏色吸到紙張色票）→ 是「剪紙拼貼肖像」，沒有人形關節／兩腳釘（全身紙偶偶才要 brads，那要走 AI 生圖，不像本人）。

## 標註檔（`*.annotation.json`）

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

- `canvas` 必須等於插圖像素尺寸；`region`、`protect` 都是原圖整數像素座標。
- `sequence` 從 1 起連續，代表**敘事順序**（場景鋪墊 → 主角/物件 → 動作 → 結果），不是左右順序。
- `subtitle` 填該元素對應的字幕原文（來自 SRT）。`render.py --srt` 會用它把元素時序對齊到該句字幕（−120ms 起畫）。
- 重疊時：**後畫的在 `sequence` 後面，它的 `region` 會自動從前面元素的遮罩扣掉**；若前一個元素框太大、會擋到後面的主體，把後面主體的位置填進前一個元素的 `protect`。
- `accent`（選填）：`underline`（底線）／`highlight`（螢光筆）／`circle`（手繪圈）——**預設不畫**（`--accents` 才開；使用者偏好：不要藍色圈圈、也不要紅色底線）。真要用就只挑 1–2 個重點元素，並用 `accentColor` 指定色碼。

## 工作流程（每一步做完停下等確認）

1. **分鏡（不生成圖片）**
   ```bash
   <ENV_PY> skill/scripts/srtkit.py 字幕.srt --target-sec 30 --min-sec 25 --max-sec 35 --out plan.json
   ```
   只有主題時：先寫口播稿（短片 50–60 秒、一支一個主題）→ 產生 SRT → 再跑 `srtkit.py`。
   輸出：每幕編號、核心意思、畫面主體、對應字幕區間、`sceneDurationMs`。**停，等確認。**
   **一句一幕、影格對齊**：多幕（每句一幕）時用這支一次生出每幕 SRT＋annotation＋切點（內建節奏，**不用下旗標**：元素提早 1 秒畫完＝`--finish-early 1.0`、切點＝下一句開始 −0.05 秒＝`--lead-cut 0.05`、起畫提早 0.10 秒＝`--start-early 100`、全部對齊 fps 影格）：
   ```bash
   <ENV_PY> skill/scripts/plan_scenes.py work/final.srt --work-dir work --img-dir img        --canvas 720x1280 --audio audio/narration.mp3 [--labels labels.json]
   ```
   產出 `work/scene-01.srt`、`img/scene-01.annotation.json`（每幕 1 個元素、region＝整張畫布）、`work/cuts.txt`、`work/manifest.json`。之後再照第 3 步改 `region`／加第二個元素（同一句 2–3 個元素就自己複製成多個 element）。annotation 裡已寫 `renderHints`（noSync、holdMs 0），render 會自動套，**不用再加 `--no-sync`／`--hold-ms 0`**。
2. **線稿**：照 `references/image-prompts.md` 的生圖引導——先寫「圖 brief」（2–4 個元素、各有動作、位置）→ 選風格 preset（A 馬克筆塗鴉＝預設最穩；B 水墨淡彩；C 紙偶／剪紙偶戲）→ 套模板生圖 → **自己用視覺看一次圖，逐條照「生圖檢查（強制）」核對；沒達到預期就改提示詞重新生成（最多 2–3 次）**。命名 `assets/whiteboard/<專案>/scene-01-<名稱>.png`。**停，展示並等確認。**
   - 若畫面有**真實人物**（公眾人物）→ 不走生圖，改抓授權照片走 `photo2lineart.py`（見「真實人物：照片 → 手繪稿」）。
3. **自動分區**
   ```bash
   <ENV_PY> skill/scripts/autoregion.py 圖片.png --out 同名.annotation.json \
       --preview 同名-check.png --duration-ms <sceneDurationMs> --max-elements 6
   ```
   看 `-check.png`：框有沒有框到主體、有沒有把兩個主體黏在一起（可調 `--density`、`--min-ink`、`--max-elements`）。
   然後用字幕與畫面手動修正：`sequence` 改為敘事順序、`subtitle` 填字幕原文、`label` 取好懂的名字、必要時改 `region` / 加 `protect`。**停，展示檢查圖與清單，等確認。**
4. **預覽台**：用 Chrome / Edge 開 `skill/assets/preview.html` →「打開資料夾」選該幕所在資料夾 → 拖框、調順序、改時間與字幕、播放看揭示 → 「儲存本場景」寫回 JSON（非 Chrome/Edge 會改成下載）。**停，等確認。**
5. **渲染**
   ```bash
   <ENV_PY> skill/scripts/render.py 圖片.png 同名.annotation.json 成片.mp4 \
       --size 9:16 --long-edge 1280 --fps 30 \
       [--srt 字幕.srt] [--audio 旁白.m4a] [--fill bloom|wipe] [--camera focus|off] \
       [--no-pen] [--accents] [--paper auto] [--ink-only] [--line-pause 0] \
       [--ink-block auto] [--ink-c auto] [--hold-ms auto]
   ```
   `--ink-only`：只畫線稿、不上色（成片停在線稿）。`--ink-block` / `--ink-c`：**預設 auto**——墨線覆蓋率 <10%（紙偶等柔邊圖，實測 3–8%）自動用 21/6，深色描邊的圖（馬克筆／水墨 15–35%）用 15/10；手動給旗標才覆蓋。`--line-pause N`：每個元素線稿畫完後、上色前停 N ms（猜謎／教學節奏）。

   **固定要給的參數（每支片都一樣要寫）**
   | 工具 | 固定要給 | 備註 |
   |---|---|---|
   | `render.py` | `--size` `--long-edge` `--fps` `--srt` | 例如 `--size 9:16 --long-edge 1280 --fps 30 --srt work/scene-01.srt`；單幕要混音才加 `--audio` |
   | `merge.py` | `--inputs …` `--output` | 轉場預設 flip 450ms，不用寫 |
   | `checkpauses.py` | 影片路徑＋`--cuts work/cuts.txt` | 有刻意收尾停頓時必給 cuts |
   | `checkvideo.py` | 影片路徑＋`--expect 9:16`（或 16:9） | 比例要對 |
   | `plan_scenes.py` | `final.srt` `--work-dir` `--img-dir` `--canvas` `--audio` | 其餘已內建、不用給：`--finish-early 1.0`（提早 1 秒畫完）、`--lead-cut 0.05`、`--start-early 100`、`--tail-pad 0.6`、影格對齊 |

   其餘全部**自動／預設**（不用下）：**提早 1 秒畫完（`--finish-early 1.0`）／切點 −0.05（`--lead-cut`）**、墨線參數（auto）、紙底色（auto）、accent（預設關）、`setsar`（自動寫）、`renderHints` 的 noSync／holdMs（plan_scenes 寫、render 自動讀）、轉場（flip 450ms）、`crf 20`、`fps 30`、bloom 面積分位數＋起始 8%。
   抽查 3 幀：開場（乾淨紙底）、任一中段（未輪到的元素不露線）、結尾（完整圖）與音字同步。**停，等確認。**
   渲染完跑 `checkpauses.py 成片.mp4`（多幕在合併後跑）確認沒有非預期停頓（見「停頓檢查（強制）」）。
   合併完（含混音）跑 `checkvideo.py 成片.mp4 --expect 9:16`（或 16:9）確認尺寸／比例標記（見「出片檢查（強制）」）。
6. **多幕合併**（僅多幕）
   ```bash
   <ENV_PY> skill/scripts/merge.py --inputs s1.mp4 s2.mp4 --output final.mp4 \
       [--transition flip|slide|fade|wipe|smooth|circle|none] [--transition-ms 450]
   ```
   預設 `flip`（翻頁：舊頁以左緣為軸翻走——透視擠壓＋明暗＋陰影——露出新的一頁；逐幀合成）。`slide` 是橫向滑入，`none` 是硬切。轉場時間用「上一幕尾巴墊 T + 重疊吃回」，總長與各幕本地時間軸都不變（旁白／字幕不必重算）。輸入含音軌時自動退回無損硬切。
7. 交付：成片路徑、每幕秒數、使用的指令。
   - **多幕手動切點**：切點對齊 30fps 影格（`cut_f = round(cut*30)`），每幕 `sceneDurationMs` 設成整數影格；render 配 `plan_scenes.py` 寫的 `renderHints`（自動 noSync＋holdMs 0；`--no-sync` 現在不會再被字幕結尾拉長）。否則每幕多 1–2 幀，9 幕累加會漂 0.5 秒 → 字幕跟旁白不同步、最後一幕在該結束時還沒畫完。
   - 放進 repo／對外分享的範例成片**不帶音軌**（旁白是私有克隆聲，不外流）：`ffmpeg -i in.mp4 -c:v copy -an out.mp4`。

## 安裝與環境

```bash
python skill/scripts/prepare_env.py --check   # 探測
python skill/scripts/prepare_env.py          # 建 .venv 並安裝 opencv-python / numpy / Pillow / av
```
成功後末行是 `ENV_PY=<路徑>`；之後的渲染指令都用這個解譯器。系統有 `ffmpeg` 會用它做 H.264 轉檔與混音，沒有時退回 PyAV（僅影像）。

## 一幕一句（避免停頓）

- **一句字幕一幕**：兩個元素對應的句子不同（句子間有換氣空檔，音檔常見 0.5–0.8 秒）→ **分成兩幕**（各自一張圖、各自 `render.py`，中間 `merge.py` 會翻頁），不要塞在同一張圖的上下半。
  - 反例：衛星（cue4）和錢袋（cue5）畫在同一張圖 → 衛星畫完要等 cue5 才輪到錢袋 → 中間 0.6 秒整頁不動。
  - 正解：衛星一幕、錢袋一幕，中間翻頁轉場。
- 同一句裡的 2–3 個元素才可以放同一幕（照 `sequence` 順序畫，元素 `durationMs` 蓋到該句結束）。
- **每幕提早約 1 秒畫完**（使用者 2026-12 定案；`plan_scenes.py` 的 `--finish-early` 預設就是 1.0，**不用下旗標**，要改才給）：元素 `durationMs` 收到「句子結束前 1.0 秒」→ 最後 1 秒是沒有鉛筆的完整圖＋字幕還在唸，觀眾看得完再翻頁；不要念完才剛畫完、馬上轉場。
  - 切點 `cut = 下一句開始 − 0.05 秒`（`merge.py` 翻頁 0.45 秒在 cut 之後），所以完整圖實際停留約 1.3 秒。
  - 對應做法：`fe = (cue_end − 1.0 − cut) × fps`、`fs = (cue_start − cut) × fps − 3`、`--no-sync --hold-ms 0`、`cut` 對齊 30fps 影格。
- 只有「同一句、兩個元素」才需要一個元素接一個元素；跨句就拆幕。

## 出片檢查（強制）

交付前（多幕＝合併＋混音之後）跑：

```bash
<ENV_PY> skill/scripts/checkvideo.py 成片.mp4 --expect 9:16     # 橫式用 --expect 16:9
```

它檢查：寬高、**SAR 必須 1:1、DAR 必須等於期望比例**、幀率、長度、音軌長度。

- `[FAIL] SAR 沒標或不是 1:1` → 播放器（實測 Telegram 內建／網頁播放器）會把直式片當**正方形壓扁**。
  `render.py` 與 `merge.py` 已自動寫 `setsar=1`；舊檔／外部轉檔就重壓一次：
  `ffmpeg -i in.mp4 -vf setsar=1 -aspect 9:16 -c:v libx264 -crf 23 -c:a copy -movflags +faststart out.mp4`
- `[FAIL] 尺寸不是期望的 9:16` → 你用了錯的 `--size`，重出。
- 音軌長度差 > 0.35s → 混音沒對齊，回去看 `-shortest`／`apad`。
- `[ok] 出片檢查通過` 才交付；exit code 0＝過、1＝沒過。

## 停頓檢查（強制）

渲染完（多幕就在合併＋混音之後）跑：

```bash
<ENV_PY> skill/scripts/checkpauses.py 成片.mp4
```

它逐幀縮圖比對，列出「畫面靜止 ≥ 250ms」的區段（結尾 hold 不算）並提示 `pause a–b (x.xxs)`。

**有刻意留收尾停頓時**（上面「每幕提早 1 秒畫完」）→ 加 `--cuts 幕切點檔`：一行一個切點秒數（含最後總長），切點前 ≤ `--hold-max`（預設 1.8 秒）的靜止會標成 `[收尾停頓，預期]`、不算停頓；剩下的才是要修的真停頓。

- 有列出 → 修：① 下一個元素 `startMs` 提早（直接接在前一個元素結束）② 或把這兩句**拆成兩幕**（最乾淨）③ 或縮短音檔句子間隔；改完重跑 `checkpauses.py`。
- 沒列出 → 過關。
- 若停頓段其實是「慢速上色、鉛筆還在山坡上」→ 可判為正常；門檻可調 `--min-ms 400`／`--thr 0.35`。
- `--strict` 可讓它回傳 exit code 1（腳本／CI 用）。

## 品質檢查

- 沒有非預期停頓（`checkpauses.py` 輸出 `[ok]`）。
- 出片檢查通過（`checkvideo.py` 輸出 `[ok]`：SAR 1:1、DAR 符合 9:16 或 16:9）。
- 首幀是乾淨紙底，沒有任何提前露出的線條或色塊。
- `canvas` 等於原圖尺寸；所有 `region` 是整數且落在畫布內；`sequence` 與字幕敘事順序一致。
- 中段幀：未開始的元素、前面元素的 `protect` 區域都不露線。
- 上色只從墨線往外擴散（`bloom`）或由上而下（`wipe`），沒有矩形接縫（紙底色預設取自插圖四角；**四角是彩色紙片（雲、紙偶）時會被判成彩色 → 明確給 `--paper "#F3E3C2"`**）。
- 每個元素結束時，該區 `region` 內的畫面應完整出現；全部結束後至少停留 0.5 秒完整圖。
- 字幕位置：直式預設底部留 20% 字幕帶；字級預設 `高/34`，句太長會自動縮字（最多 2 行）。
- 有 `--audio` 時：影片長度 ≥ 音檔長度（`render.py` 會自動把總長拉到音檔長度）。
- 鏡頭（`--camera focus`）：元素開始前鏡頭要對到該元素（緩動 450ms）；全部畫完要拉回全景並停留 ≥ 0.5 秒；有開 `--accents` 時，`accent` 在拉回後仍要留在畫面上。
- 預設不畫 accent（`--accents` 才開）；真要用時不要對每個元素都加，同一個畫面 1–2 個重點就好。

## 常見問題

- **自動分區只有 1 個框**：插圖主體被線連在一起或太密 → 調低 `--density`（預設 0.08）或調小 `--cell`；或直接在預覽台手動拆框。
- **某元素顏色沒上完 / 有殘影**：該元素 `region` 與後面的元素重疊太多，把 `region` 收緊或調整順序。
- **想更快**：`--fps 24`、`--long-edge 720`、`--fill wipe`（距離場較省）。
- **想更慢、更柔和的筆觸**：提高元素 `durationMs`，或 `--ink-ratio 0.7`。
- **筆跡看起來斷斷續續**：線稿線條太淡或太粗 → 生圖時要求「深灰、清楚的墨水線」。
