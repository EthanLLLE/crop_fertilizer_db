# 資料品質與來源裁決

本專案採三層來源策略：官方網頁作為可重抓的結構底稿，純文字版用來尋找缺漏與快速比對，PDF頁面作為內容衝突的最終裁決依據。網頁原始JSON、HTML及表格均保留不變；經校正的內容另存為 preferred layer。

## 本次校正

| 網頁ID | 作物 | 問題 | 處理 | 手冊頁／PDF頁 |
|---:|---|---|---|---:|
| 3 | 甘藷 | 網頁缺栽培及土壤段落 | 由文字版補齊、PDF核對 | 31／43 |
| 34 | 甜柿 | 網頁缺栽培及土壤段落 | 由文字版補齊、PDF核對 | 75／87 |
| 138 | 豆薯 | 缺段，且氮肥值仍為舊版 | 補齊段落；採PDF表格 | 87／99 |
| 132 | 洋蔥 | 缺段；氧化鉀與堆肥未更新 | 補齊段落；採PDF表格 | 105／117 |
| 137 | 毛豆 | 缺段且採舊版季作數值 | 補齊段落；採PDF表格 | 115／127 |
| 156 | 甜高粱 | 「基肥氮氣量」誤植 | 修為「基肥氮量」 | 142／154 |

校正後127筆 preferred entries 均具備栽培要點、土壤適應性與施肥要點。其餘121筆仍標為 `web_extracted`，代表尚未逐筆完成PDF人工核對；不能將「結構完整」解讀為「全書逐字校訂完成」。

## 品質欄位

- `review_status`: `web_extracted` 或 `pdf_verified`
- `preferred_source`: `official_web` 或 `pdf_verified_overlay`
- `correction_applied`: 是否套用校正層
- `manual_printed_page`、`pdf_page`: 核對定位
- `content_sha256`: 原始網頁HTML雜湊

## 使用建議

一般查詢應使用 `entries.*` 與 `preferred_tables.*`；若要查證來源或重現差異，使用 `raw/`、`tables.*`、SQLite的 `source_tables` 及 `data_quality_issues`。純文字版有OCR錯誤及表格欄位折行，不應直接覆蓋PDF核定值。
