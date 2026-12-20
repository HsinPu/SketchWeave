# 真實人物：抓授權照片 → 手繪稿

公眾人物（政治人物、企業家、名人）用 AI 生圖常常「不像」，模型也不認人名。
做法是：**抓一張授權清楚的照片 → `photo2lineart.py` 轉成紙底墨線稿 → 走原本的 SketchWeave 流程**。

## 1. 找圖：只挑這幾種授權

| 來源 | 授權 | 要怎麼標 |
|---|---|---|
| SpaceX 官方 Flickr（CC0） | 公開領域（可商用、免署名） | 免標 |
| 美國政府照片（NASA、白宮…） | 公眾領域（PD） | 免標 |
| Wikimedia Commons 標 CC0 / PD | 免署名 | 免標 |
| Wikimedia Commons 標 CC BY | 要署名 | 影片說明寫「照片：作者 / CC BY xx」 |
| Wikimedia Commons 標 CC BY-SA | 署名＋衍生作品同授權 | 影片與 repo 都要標 |

**不要用**：Getty、Reuters、AP、新聞網站、社群平台截圖（沒有明確授權就不要）。
不確定授權就不放；寧可換一張。

### 怎麼拿 Wikimedia 的圖（免 API key）

```bash
# 1) 用 Wikipedia 條目找 lead image（通常是最合適的正面照）
curl -s -A "SketchWeave/1.0 (your@email)" \
  "https://en.wikipedia.org/w/api.php?action=query&titles=Elon%20Musk&prop=pageimages&piprop=original%7Cname&format=json"

# 2) 查這張圖的授權與網址（LicenseShortName / Artist / thumburl）
curl -s -A "SketchWeave/1.0 (your@email)" \
  "https://commons.wikimedia.org/w/api.php?action=query&titles=File:Elon%20Musk%202015.jpg&prop=imageinfo&iiprop=url%7Csize%7Cextmetadata&iiurlwidth=1200&format=json"
```

`extmetadata.LicenseShortName.value` 就是授權（`CC BY 2.0`、`CC BY-SA 4.0`、`CC0`…），`extmetadata.Artist` 是作者。
搜尋用 `https://commons.wikimedia.org/wiki/Special:MediaSearch?search=<人名>&type=image`（或直接看 Wikipedia 條目第一張圖）。

## 2. 轉手繪稿

```bash
<ENV_PY> skill/scripts/photo2lineart.py 照片.jpg 手繪稿.png \
    --size 9:16 --long-edge 1280 \
    [--fill 0.45] [--k 4] [--block 31] [--detail 9] [--outline 4] \
    [--paper "#F5EBD7"] [--band 0.16] \
    [--crop x0,y0,x1,y1] [--no-cutout] \
    [--box-out 手繪稿.box.json]
```

輸出：畫布＝紙底 `#F5EBD7`、上方留 4%、下方留字幕帶（`--band`），人物是「墨線＋淡彩平塗」；
`--box-out` 會寫出建議的元素 `region`（直接複製進 `annotation.json`，不用再 autoregion）。

步驟：`grabCut 去背` → `雙邊濾波 + 自適應閾值取線` → `人物外輪廓描粗` → `k-means 平塗淡彩`。

## 3. 參數怎麼調

| 問題 | 調法 |
|---|---|
| 線太多、臉上都是雜點 | `--block 41 --detail 14`（線變少） |
| 線太少、五官不見 | `--detail 6` |
| 臉色太深或太花 | `--fill 0.25`（或 `--fill 0` 只有線稿） |
| 背景沒去乾淨 | 先 `--crop x0,y0,x1,y1` 裁到人；或 `--no-cutout`（整張轉線稿） |
| 輪廓太粗／太細 | `--outline 2`／`--outline 6` |
| 人太小、周圍很多空白 | 先 `--crop` 裁到人物（引擎也會 trim，但先裁更好抓線） |
| 想更像「速寫」 | `--fill 0 --detail 8 --outline 5`（只有線＋粗輪廓） |

## 4. 生完檢查（跟一般插圖一樣強制）

- [ ] **像本人**：一眼認得出來
- [ ] 背景是乾淨紙色（沒有殘留背景、沒有雜點）
- [ ] 五官完整（眼睛、鼻子、嘴巴沒被閾值吃掉）
- [ ] 墨線連續、不是一片灰（bloom 上色才不會慢）
- [ ] 淡彩別太深（深色大區塊會拖慢上色）
- [ ] 授權已記錄（來源網址、作者、授權）→ 寫進影片說明／`CREDITS.md`

## 5. 限制

- 只適合**單人特寫／半身**；多人合照先用 `--crop` 切出一個人
- **橫式（16:9）**：不要把直式照片 `--crop` 成 16:9 橫幅（會只剩眼睛到下巴、整顆頭不見）→ 直接 `--size 16:9 --band 0.14` 用整張照片；頭高可頂滿 ~82%，左右會留白；要填滿就跟另一個元素放同一頁（左頭、右火箭）
- 側臉、戴帽子、逆光、臉太小 → 容易抓不到線，換一張照片比較快
- 傳統 CV（不是生成模型）：風格固定（墨線＋平塗），不會變 Q 版或誇張卡通
- 想更卡通 → 只能走 AI 生圖（但就不保證像）

## 6. 紙偶風（preset C）：`--paper-cut`

```bash
python skill/scripts/photo2lineart.py photo.jpg scene-01.png --size 9:16 --long-edge 1280 \
    --block 51 --detail 14 --fill 0.25 --outline 5 --k 5 --paper-cut \
    --palette "#EFE0C4,#EBC9A6,#D9A47F,#8A5A3C,#3A3330,#E0705A,#4F9E97" \
    --box-out scene-01.box.json
```

- 做法：k-means 把人物拆成 k 片平塗色紙片（大片先鋪底、小片疊上去），每片加投影（`--shadow 0.30`）＋紙邊（`--edge 3`）＋外框細線，最後疊墨線與紙紋。
- `--palette`：每片顏色吸到最近色票（Lab 距離）→ 跟 preset C 同一組紙張色；不放就用照片膚色（自然一點）。
- `--k 4–6`：越大越多層；太小會糊成 2–3 片。色票若只有 1 個紅色，膚色片很容易被吸成紅色 → 色票裡要放 2–3 個膚色／棕色。
- `--fill` 在 `--paper-cut` 下不影響配色（仍是 k 片平塗）；`--block/--detail/--outline` 仍控制墨線。
- 這是「剪紙拼貼肖像」（色紙層疊＋投影），**沒有人形關節／兩腳釘**；要全身紙偶偶（brads、可動關節）就走 preset C 生圖，但不會像本人。
