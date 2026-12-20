# 生圖引導：怎麼讓 agent 生出「好看、可用」的白板插圖

SketchWeave 只會把圖畫出來，**圖的美術決定成片**。這份文件是給 agent 的生圖流程：
先寫 brief → 選風格 preset → 套模板 → 用 vision 檢查 → 不合格就照「失敗對照表」改提示詞重生。

> 工具：`image_generate`（MiniMax `image-01`，純文生圖；`aspect_ratio` 只有 `portrait` 9:16、`landscape` 16:9、`square` 1:1；9:16 出 720×1280，一次一張約 10–15 秒）。
> 用別的模型也可以，模板照用。

## 1. 先寫「圖 brief」（每次生圖前 30 秒）

```
幕：<sceneId>
核心意思：<一句話>
元素（2–4 個，依出場順序）：
  1. <名詞> — <在做什麼／表情／大小> — 位置 <上/中/下 or 左/右>
  2. ...
不要出現：文字、數字、標籤、其他主題
```

規則：

- 一幕 **2–4 個元素**，每個元素都要有「動作或表情」，不要只是一個名詞。
- 元素之間要**分開**（後面 autoregion 才切得開）；彼此重疊的主體請改構圖，別硬塞。
- 只畫這一幕要講的東西，不要背景故事。

## 2. 選風格 preset（挑一個，整支影片用同一個）

**A. 馬克筆塗鴉（預設，最穩、最好看）**

```text
Hand-drawn whiteboard explainer illustration, bold dark charcoal marker outlines with confident
uniform line weight, flat muted color fills, on warm cream paper. <SCENE: 每個元素一句，含位置與動作>.
COMPACT composition that fills the whole frame edge to edge (only small margins; subjects span
nearly the full width). Small decorative details: tiny stars, dashes, a soft ground line.
Limited palette: charcoal, cream, coral red, mustard yellow, teal. Flat 2D editorial doodle,
clean background, <vertical|horizontal> composition. No text, no letters, no numbers, no labels,
no watermark, no 3D, no gradients, no photorealism.
```

**B. 水墨＋淡彩（漂亮但要有心理準備：大色塊會讓上色段變慢）**

```text
Ink-and-watercolour explainer illustration: loose brush-pen line art in dark charcoal ink with
visible stroke texture, soft watercolour washes in coral red, mustard yellow and teal, warm cream
paper background, subtle paper grain. <SCENE>. Hand-drawn storybook feel, rich details, lots of
clean negative space, <vertical|horizontal> composition. No text, no letters, no numbers, no labels,
no watermark, no 3D, no photorealism.
```

- 用 B 時：色塊要**淡、面積小**；大片深色（深海底、夜空）會被當成墨線，起筆段會變成大塊黑。
- 想要「乾淨線稿」風：把 A 的 `flat muted color fills` 拿掉，改成 `white paper, line art only`。

**C. 紙偶（paper puppet／剪紙偶戲）**

```text
Handmade paper puppet / paper cut-out illustration: everything is made of layered scissor-cut
paper pieces with flat muted colours (cream, coral red, mustard yellow, teal, charcoal) on a
warm cream paper background, each piece has a thin darker paper edge and a soft drop shadow,
small metal brads / rivets at the joints (shoulder, elbow, hip), slightly rough cut edges,
visible paper grain, like a little paper puppet theatre. One rich scene, compact composition
filling the frame: <SCENE: 每個元素一句，含位置與動作>. Flat 2D, frontal view, clean
background, <vertical|horizontal> composition. Absolutely NO text, NO words, NO letters,
NO numbers, NO labels, NO logos, no 3D render, no photorealism.
```

- 用 C 時：**沒有深色描邊**——引擎靠「紙片邊緣＋投影」抽線，照樣會沿邊緣落墨再暈開上色（已實測 OK）。
- 不要讓紙偶／紙片是深色大面積（投影會被當成墨線，起筆段會變一片黑）；背景要單一素紙。
- 關節的兩腳釘（brads）是這個風格的靈魂，記得寫進提示詞；每個角色都要有可動關節（肩、肘、髖）。
- 整支影片用同一套紙張色＋同一組平塗色；不要混 A/B 風。
- **墨線參數免下**：紙偶的邊是柔和的紙邊、不是深色描邊 → render 會自動偵測（墨線覆蓋率 <10% 就用 `--ink-block 21 --ink-c 6`，馬克筆／水墨用 15/10）；要覆蓋才手動給旗標。紙底色用「連到邊界最大色塊」判，四角有色塊也抓得對。
- **紙底色**：紙偶圖的四角常是彩色紙片（雲、草地）→ render 的 auto 紙底會變彩色，一律加 `--paper "#F3E3C2"`（實測場景整面變橘紅就是這個原因）。
- **真人照片走這風**：不用 AI 生圖（不像）→ `photo2lineart.py ... --paper-cut --palette "#EFE0C4,#EBC9A6,#D9A47F,#8A5A3C,#3A3330"`（k 片色紙層疊＋投影＋紙紋，見 `real-people-photos.md` 第 6 節）。
- **分區注意**：紙片的投影會把相鄰元素黏在一起，`autoregion.py` 實測只切出 1–2 個大框 → 紙偶風格要**手動寫 `region`**（或用 `--preview` 看過再微調），別直接相信自動分區。

實際生成範例：`style-samples/preset-a-marker.jpg`（A）、`style-samples/preset-b-watercolour.jpg`（B）、`style-samples/preset-c-paper-puppet.jpg`（C）。

## 3. 把 brief 套進模板（實際用的句子）

```text
<風格句>  One rich little scene: <元素 1 描述>, <元素 2 描述>, and <元素 3 描述>.
COMPACT composition that fills the whole frame edge to edge (subjects span nearly the full width;
a clear gap of plain paper between the clusters, about 1/4 of the frame — no big empty borders).
Small decorative details: <2–3 個小裝飾>. Limited palette: charcoal, cream, coral red, mustard yellow, teal.
Flat 2D editorial doodle, clean background, vertical composition.
No text, no letters, no numbers, no labels, no watermark, no 3D, no gradients, no photorealism.
```

要點：**不要寫 `generous whitespace` 或 `big empty space`**——模型會把主體畫得很小、四周留一大片紙，成片就一堆空白。
改成 `COMPACT ... fills the whole frame`、`subjects span nearly the full width`，只在兩個 cluster 中間留 ~1/4 畫面的紙縫。

範例（大腦 → 眼睛／燈泡 → 鉛筆）：

```text
... One rich little scene: a cute doodle brain in the upper part, two bold curved arrows leaving it
— left to a big friendly eye, right to a glowing lightbulb — and a large pencil drawing a wavy line
at the bottom. Small decorative details: tiny stars, dashes, a soft ground line. ...
```

## 4. 生完先用 vision 檢查（逐條）

- [ ] **線深色、粗、連續**（引擎靠這層墨線抽骨架；細灰線會讓筆跡斷斷續續）
- [ ] **沒有文字／字母／數字／標籤**（模型很愛偷加偽文字，一定要放大看）
- [ ] 主體 2–4 個、彼此分開、中間有明顯紙縫（~1/4 畫面）
- [ ] **構圖填滿**：主體佔畫面大部分寬度、四周沒有大片空白（主體不要貼死邊，留 2–3% 邊距就好）
- [ ] 背景單一暖米黃、沒有紋理或漸層（`--paper auto` 由四角取樣）
- [ ] 配色 ≤ 3 個強調色、色塊平塗或很淡的渲染
- [ ] 有「設計感」：有小裝飾（星點、短線、地面線）、粗細一致、不是散落的 icon

## 5. 失敗對照表（看到什麼 → 提示詞怎麼改）

| 問題 | 改法（加進提示詞） |
|---|---|
| 太稀疏、像散落的 icon | 加 `One rich little scene:`、`Small decorative details: tiny stars, dashes, a soft ground line`、每個元素加動作 |
| 線太細、很淡 | 換 preset A：`bold dark charcoal marker outlines, confident uniform line weight`（不要用 `thin pencil sketch`） |
| 顏色太淡、太花 | `flat muted color fills`、`Limited palette: charcoal, cream, coral red, mustard yellow, teal` |
| 出現偽文字／亂碼 | 重生，並在句尾加 `(NO letters, NO digits, NO characters, no boxed symbols)`；還是有就換題材 |
| 兩個主體黏在一起 | `two clearly separated clusters with a clear gap of plain paper between them (about 1/4 of the frame)`（並把元素描述分開寫） |
| 主體太小、四周一堆空白 | 刪 `generous whitespace`，加 `COMPACT composition that fills the whole frame, subjects span nearly the full width`（引擎也會自動 trim 外圍） |
| 畫面太滿 | `generous whitespace, minimal background`，刪掉多餘元素 |
| 主題看不懂 | 用更具體的名詞＋動作（`a big friendly eye` 而不是 `vision`） |
| 一片深色 | 換 `flat muted color fills`／減少色塊面積（深色會被當墨線） |

重生最多 2–3 次；每次只改 1–2 個詞，才知道是哪句生效。挑最好的那張，不要一直重抽。

## 7. 橫式（16:9）

- 用 `aspect_ratio=landscape`；提示詞把 `vertical` 改 `horizontal`、`COMPACT WIDE composition that fills the whole frame edge to edge`。
- 兩個元素寫 **LEFT cluster / RIGHT cluster**（左右分欄）。
- **單一主體常被畫得很小** → 加 `EXTREME CLOSE-UP: ... fills almost the entire frame, cropped at the edges`（「火箭從底到頂填滿、煙霧裁在底邊」這類描述）。
- 橫式的空白容忍度低：主體最好佔到畫面寬度 70% 以上，否則在 1280×720 裡會變得很小。

## 6. 用自己的圖也可以

手繪掃描、Procreate、向量圖轉 PNG 都行，只要：淺色單一底、深色線、留白足、主體分開。
`examples/musk-30s/` 是完整的範例包（照片手繪稿 `scene-01` ＋ AI 插圖 `scene-02`–`05` ＋ 標註 ＋ SRT ＋ `demo.mp4`）。
