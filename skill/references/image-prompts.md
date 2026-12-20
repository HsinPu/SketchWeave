# 插圖提示詞模板（白板手繪）

SketchWeave 的畫面來自一張插圖：引擎只會「把圖畫出來」，所以圖的美術決定成片好不好看。
下面是實際用過、能穩定生出可用線稿的提示詞模板（英文，貼給 image_generate 或你的生圖工具）。

## 通用模板

```text
Minimal hand-drawn doodle illustration on warm cream beige paper background (#F5EBD7),
dark grey sketchy ink outlines, only a few small accents in red, orange and blue.
Two clearly separated clusters with big empty space between them, <vertical|horizontal> composition:
<主體 A：一句話描述，含位置與內容>
<主體 B：一句話描述>
Flat 2D, Notion-style doodle, clean, generous whitespace.
No text, no letters, no numbers, no labels, no watermark, no 3D, no photorealism.
```

重點：

- **主體一個一句**，並寫明「clearly separated / big empty space」→ autoregion 才切得開。
- 想要 N 個元素就寫 N 個 cluster，不要寫「a scene with many things」。
- 比例用 `aspect_ratio`（9:16 用 portrait，16:9 用 landscape），不要靠文字描述比例。

## 主題範例（可直接改）

**黑板＋機器人（AI 做數學）**

```text
... vertical composition: in the upper part, a small freestanding chalkboard on a wooden easel,
its surface covered only with abstract wavy squiggles, a triangle, a circle and a rising curve graph
(NO letters, NO digits, NO characters, no boxed symbols); in the lower part, a friendly boxy robot
holding a small piece of chalk up in one hand.
```

**質數螺旋＋流體波浪（數學難題）**

```text
... vertical composition: the upper cluster is a loose spiral made of many small dots,
with a few dots enlarged and coloured red; the lower cluster is a smooth flow of curved
stream lines sweeping around a small circle, with two small swirls.
```

**放大鏡＋打勾與警告（審查）**

```text
... a large magnifying glass hovering over a sheet of paper that has wavy scribble lines;
on the paper a big bold check mark and beside it a small warning triangle.
```

## 生圖檢查清單（產圖後放大看）

- [ ] 沒有任何文字、字母、數字、標籤、招牌；模型很愛偷加「偽文字」→ 放大檢查，出現就重生並在提示詞加 `(NO letters, NO digits, NO characters, no boxed symbols)`
- [ ] 背景是單一暖米黃、沒有紋理或漸層（紙色會由四角取樣，雜背景會讓 paper auto 失效）
- [ ] 墨線深色、清楚、粗細均勻（引擎靠這層墨線抽骨架，太淡會畫不出來）
- [ ] 主體彼此分開、中間留大空白（否則 autoregion 會把兩個元素黏成一框）
- [ ] 色塊可以有，但不要整片深色（bloom 上色是「由墨線往外」，深色大色塊會拖很久）
- [ ] 長邊 1280–1920 就夠；9:16 輸出用 9:16 構圖、16:9 用 16:9
- [ ] 主體別貼邊（引擎會加 4.5% 邊界與字幕帶，貼邊會被裁到）

## 用自己的圖也可以

手繪掃描、Procreate、向量圖轉 PNG 都行，只要：淺色單一底、深色線、留白足、主體分開。
`examples/demo.png` 就是用程式（PIL）畫出來的示範，不需要 AI 生圖。
