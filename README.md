# 作物施肥手冊資料庫（來源校正版）

目前版本：`0.6.0`

本專案擷取農業部「田邊好幫手」之113年農糧署《作物施肥手冊》網頁資料，
依手冊目錄選出12類、127個條目，並以純文字版補漏、PDF裁決差異，輸出CSV、JSON與SQLite。

本版同時支援部署至Supabase PostgreSQL，並可用唯讀帳號連接MaiAgent Text-to-SQL。

## 本版內容

- 127個手冊條目清冊
- 栽培要點
- 土壤適應性
- 施肥要點
- 網頁原始表格及PDF校正後的優先表格
- 原始HTML與SHA-256雜湊
- SQLite全文檢索（FTS5）
- 資料完整性及來源差異報告

六筆目標條目標為 `pdf_verified`；其餘121筆為 `web_extracted`。原始網頁層不被覆寫，應用程式預設使用校正後的 preferred layer。

## 執行

```bash
python -m pip install -r requirements.txt
python src/scrape.py
```

若已有列表端點的JSON快照，可離線重建：

```bash
python src/scrape.py --snapshot path/to/taifer_list.json
```

## 部署至Supabase並串接MaiAgent

完整步驟：

- [Supabase免費版部署](docs/SUPABASE_DEPLOYMENT.md)
- [MaiAgent Text-to-SQL串接](docs/MAIAGENT_SETUP.md)

Windows快速部署：

```powershell
Copy-Item .env.example .env
notepad .env
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\deploy_supabase.ps1
```

此流程目前只建立私有的 `fertilizer` schema並匯入資料。完成Supabase驗收後，
日後要串接MaiAgent時，再獨立執行：

```powershell
.\scripts\prepare_maiagent_connection.ps1
```

它會建立只能查詢7個AI檢視表的 `maiagent_reader` 帳號，並在畫面顯示可貼入MaiAgent後台的connection string。

## 輸出

```text
output/
├── raw/taifer_indexpost_general_crops.json
├── data/entries.csv
├── data/entries.json
├── data/preferred_tables.csv
├── data/preferred_tables.json
├── data/fertilizer_recommendations.csv
├── data/fertilizer_recommendations.json
├── data/excluded_site_entries.csv
├── data/tables.csv
├── data/tables.json
├── db/fertilizer_handbook.sqlite
└── reports/
    ├── source_differences.csv
    ├── source_differences.json
    └── validation_report.json
```

PostgreSQL相關檔案：

```text
database/001_schema.sql
database/002_reader_role.sql.template
database/verify.sql
src/import_postgres.py
src/configure_maiagent_reader.py
scripts/deploy_supabase.ps1
scripts/prepare_maiagent_connection.ps1
```

結構化施肥推薦目前先提供水稻試點（官方網頁表1至表7，共124筆欄位化紀錄），原始格線仍保留。
數值會帶來源表格、列欄位置及核對狀態；`pending_source_review` 代表尚未逐筆PDF核對，不能當作已核定推薦。
可查SQLite的 `v_fertilizer_recommendations`，或Supabase的 `fertilizer.v_agent_fertilizer_recommendations`。

洋蔥新增20筆施肥紀錄及8筆栽培規則，甘藷新增26筆施肥紀錄及6筆栽培規則，毛豆新增16筆施肥紀錄及5筆栽培規則。栽培規則輸出為
`output/data/cultivation_recommendations.json` 與同名 CSV，也可查 SQLite 的
`v_cultivation_recommendations` 或 PostgreSQL 的 `fertilizer.v_agent_cultivation_recommendations`。
豆薯、甜高粱與甜柿合計新增61筆施肥紀錄及13筆栽培與管理規則。甜柿按樹齡及每株堆肥條件保存年度用量。
洋蔥來源已有 PDF 校正版，新增結構化紀錄仍保留待審狀態。

甘藷施肥資料以 `basis=general` 區分一般推薦與分配率，以
`basis=soil_test_adjustment` 標示依有效性磷或鉀調整的推薦量。
兩類用量不得相加。檢測值落在原表的空隙時，保留未匹配狀態。
原表以 `--` 表示的項目保留為未列數值。

## SQLite查詢範例

```sql
SELECT category, crop_name, soil_adaptation
FROM v_crop_overview
WHERE crop_name LIKE '%高粱%';
```

```sql
SELECT crop_name, fertilization_notes
FROM entry_search
WHERE entry_search MATCH '酸性 土壤';
```

```sql
SELECT e.crop_name, p.caption, p.grid_json, p.source
FROM preferred_tables p
JOIN handbook_entries e ON e.entry_id = p.entry_id
WHERE e.web_id IN (132, 137, 138);
```

```sql
SELECT crop_name, nutrient, stage, value_min, value_max, unit, conditions_json
FROM v_fertilizer_recommendations
WHERE web_id = 1 AND nutrient = 'P2O5'
  AND json_extract(conditions_json, '$.season') = '一期作';
```

## 重要限制

1. 網頁資料可能有轉錄錯誤。本版已針對6筆已知問題建立可追溯校正層，詳見 `docs/data_quality_report.md`。
2. 官方列表共有139筆一般作物；本專案依第七版目錄選出127筆，另將12筆排除紀錄列於 `excluded_site_entries.csv`。
3. 甘藷、甜柿、豆薯、洋蔥、毛豆的官方網頁原始內容仍採舊式格式；preferred layer 已補齊，原文則保留供核對。
4. 結構化推薦已按四批擴充至全手冊，且仍待逐筆PDF核對；其他作物尚未正規化。
5. 公開發布前應確認資料授權；程式碼授權與資料內容授權應分開處理。
6. 不應把原始PDF直接提交到GitHub。
7. Supabase免費專案可能在一週無活動後暫停且不含自動備份；GitHub中的資料與匯入程式應作為可重建來源。


## 來源

- 農業部田邊好幫手：https://m.moa.gov.tw/TaiferCrops
- 農糧署《作物施肥手冊》（增修七版，2024）

## 測試

```bash
python -m unittest discover -s tests -v
```

第二批涵蓋豆菜類4筆、薯類2筆、豆類及油類6筆、穀類7筆，共19筆條目。
新增329筆施肥紀錄及38筆栽培與土壤規則，均待逐筆來源核對。
施肥時期數值按表頭區分施用量與分配率。

第三批涵蓋根莖菜類14筆、葉菜類14筆、花菜類3筆與瓜果類13筆，共44筆條目。
新增1160筆施肥紀錄及88筆栽培與土壤紀錄。多表方案保留表名，逐次分配率標示為
`rate_basis=per_application`。複合或不完整數值保留原文，數值欄留空待核對。
栽培及土壤段落保留原文，部分土壤紀錄另列 pH 範圍。

第四批涵蓋特用作物13筆、果樹23筆、花卉12筆及綠肥與牧草9筆。
目前127筆手冊條目皆可查到整理資料。施肥數值表涵蓋123筆條目，
薄荷與蝴蝶蘭的文字用量及兩筆綠肥的管理資料存於栽培與管理檢視表。
水稻曬田與分生育階段的土壤 pH 已收錄於栽培資料。新增紀錄仍待逐筆核對。
甘蔗有效磷表的複合門檻參照較早官方手冊拆為兩組候選，保留合併原格及待覆核標記。

逐條目覆蓋狀態見 `output/reports/structured_coverage.csv`，施肥待查位置見
`output/reports/fertilizer_gaps.csv`。SQLite 的 `v_fertilizer_amounts` 與 PostgreSQL
的 `fertilizer.v_agent_fertilizer_amounts` 同時提供表格及文字來源的施肥數值。
綠肥的播種、掩施與養分含量由栽培與管理檢視表提供。

### 本機 RAG 與專家規則混合檢索

```bash
python3 src/retrieve_evidence.py '水稻曬田與氮肥' --web-id 1 --nutrient N
python3 src/retrieve_evidence.py '蝴蝶蘭液肥濃度' --nutrient N
```

JSON 同時回傳原文證據、施肥用量或濃度、分配率、栽培與土壤規則。
中文原文以詞片段比對排序，結構化資料依條目與養分查詢。
`--limit` 控制原文證據數。結果含來源與查核狀態，專家規則應先判斷適用條件，
並將待審紀錄保留為查證候選。

可傳入 `--context` JSON 物件供施肥候選比對，例如
`--context '{"season":"一期作"}'`。土壤測值放在 `soil_tests` 陣列，
每筆含 `analyte`、`method`（來源有明列時）、`unit` 和 `value`。
`condition_assessment` 列出衝突、缺少的條件與需人工判讀的表格範圍。
匹配結果仍須搭配來源覆核狀態與其他管理條件使用。

栽培條件比對目前支援有明確門檻的石灰規則，以及洋蔥依土質區分的灌溉。
pH 放在 `soil_tests`，例如 `{"analyte":"pH","value":5.9}`。
其餘栽培規則保留證據並標記 `manual_check`。

土壤適宜 pH 使用 `pH`，栽培介質適宜 pH 使用 `介質pH`。
介質電導度使用 `EC`，並提供來源指定的測定方法與單位。
聖誕紅的 EC 上限依 `stage` 選擇「直接扦插」或「移植上盆」。
「可耐受」範圍保留為證據，適宜條件判定只取明列的適宜範圍。

混合檢索的 `table_evidence` 會回傳優先來源表的標題、原始格線與來源類型。
表格來源的施肥候選可透過 `table_evidence_id` 對照表格，並依表序與原欄位追溯。
表格證據和原文證據各自受 `--limit` 限制。

RAG 索引資料可從 `output/data/rag_documents.jsonl` 匯入。每行是一則段落
或優先表格，含索引文字 `text`、來源網址、作物 ID 與 `evidence_id`。
本機混合檢索使用同一套證據 ID。更新手冊快照後應重建索引，以同步段落位置。

外部索引可依命中順序重複傳入 `--evidence-id`，或呼叫 Python
`retrieve(..., evidence_ids=[...])`。只傳 ID 也可查詢。
在本機解析成功的命中會優先顯示，找不到或超出作物範圍的 ID 會列在
`unresolved_external_ids`，便於偵測索引與資料庫版本落差。

外部索引應把每筆文件的 `corpus_revision` 隨命中傳回。
使用 `--evidence-revision` 或 Python 的 `evidence_revision` 參數即可核對。
版本不同時，檢索會要求先更新索引。舊串接仍可只傳 ID，但無法偵測同一 ID 的內容變更。

LLM 工具可使用標準輸入呼叫版本 1 的 JSON 介面：

```bash
printf '%s' '{"query":"洋蔥石灰","web_id":132,"context":{"soil_tests":[{"analyte":"pH","value":5.9}]}}' |
  python3 src/retrieve_evidence.py --request-json
```

外部命中若使用 `evidence_ids`，需一併傳入 `evidence_revision`。
`eligible_for_expert_review` 表示資料已覆核、條件相符且用量或分配率具備數值與單位。
即使為 true，仍需專家檢查同時命中的來源與管理條件。

表格來源的用量與分配率附從零起算的 `source_row_index` 和
`source_column_index`。若引用的表格超出 `table_evidence` 的排序上限，
其格線仍可在 `additional_cited_tables` 依相同的證據 ID 查到。

`output/reports/expert_review_queue.jsonl` 提供逐筆覆核清單。
完成實際覆核後，可用 JSON 陣列保存每筆 `record_id`、`fingerprint`、
`reviewer` 與 `evidence_reference`，再以 `src/scrape.py --review-decisions 路徑`
搭配既有快照重建。變更來源或記錄內容會使舊決定失效，須重新覆核。

可用獨立的本機全文索引重現 RAG 到專家工具的串接：

```bash
python3 src/search_rag_index.py '洋蔥氧化鉀' --web-id 132 |
  python3 src/retrieve_evidence.py --request-json
```

前一個程序只讀 JSONL 並以全文索引排序，後一個程序使用 SQLite
還原來源並比對結構化資料。外部向量索引可送出同樣格式的請求。

專家工具回傳的 `crop_coverage` 表示整個條目的施肥、栽培、土壤與覆核狀態，
與本次養分篩選是否命中分開。豆科綠肥及油菜綠肥請走管理資料。

作物名稱比對支援手冊括號內別名，例如高麗菜、芝麻及黃豆。名稱重疊時
優先採最長名稱，同一名稱為獨立條目時優先採該條目，例如「毛豆」。

LLM 工具的輸入定義見 `docs/expert_request.schema.json`。
田間測值應傳數字，並僅提供已知條件。JSON 介面會拒絕型別錯誤及非有限測值。

專家工具的 `crop_scope` 說明作物是從指定 ID、查詢中的名稱，或索引候選取得。
`needs_crop_confirmation` 為 true 時，候選可用於追問，應等作物確認後再用於專家覆核。

`candidate_follow_up` 提供已確認作物下，各候選仍缺少的條件及紀錄 ID。
它是候選層級的追問依據，工具呼叫方應依使用者提問挑選相關紀錄。
作物尚未確認時，先處理 `needs_crop_confirmation`。

追問補上條件後，可同時傳入 `web_id` 與 `record_ids`，只重查選定的候選。
找不到、屬於其他作物或被養分條件排除的紀錄 ID 會列在 `unresolved_record_ids`。

外部工具可啟動 `python3 src/serve_expert.py`，再向本機
`http://127.0.0.1:8765/v1/retrieve` POST JSON。輸入格式與標準輸入介面相同。
服務只監聽本機位址，並以唯讀方式連 SQLite。

本機 Ollama 有安裝嵌入模型時，可額外用向量重排全文候選：

```bash
python3 src/search_rag_index.py '洋蔥氧化鉀推薦量' --web-id 132 --embedding-model nomic-embed-text |
  python3 src/retrieve_evidence.py --request-json
```

這是全文候選的向量重排，不涵蓋全文未命中的文件。預設仍可離線只用全文索引。

加上 `--independent-semantic` 可在指定或已辨識的作物範圍內獨立搜尋向量，
並與全文結果融合。此模式即使全文零命中也可回傳候選，每次查詢會重算範圍內的向量。

```bash
python3 src/search_rag_index.py 'bulb nutrient management' --web-id 132 \
  --embedding-model nomic-embed-text --independent-semantic |
  python3 src/retrieve_evidence.py --request-json
```

若需重複查詢，可加 `--embedding-cache /path/to/vectors.sqlite` 重用文件向量。
快取依語料版本與已安裝模型的指紋分開保存。第二次查詢仍會計算查詢本身的向量。

未指定作物且查詢未提及作物名稱時，`--independent-semantic` 搭配
`--embedding-cache` 會搜尋全手冊。首次查詢會建立文件向量，後續可重用。
此模式產生的作物是索引候選，專家工具會要求確認作物。

```bash
python3 src/search_rag_index.py '栽培介質電導度與扦插' \
  --embedding-model nomic-embed-text --independent-semantic \
  --embedding-cache /tmp/crop-vectors.sqlite |
  python3 src/retrieve_evidence.py --request-json
```

可以用本機 LLM 選擇證據並回傳來源紀錄：

```bash
python3 src/ask_expert.py '蝴蝶蘭液肥的氮濃度' --web-id 96 --nutrient N
```

模型只選擇候選 ID，數值、來源和覆核結果直接取自資料。
作物未確認時，先回傳候選作物。向量搜尋可搭配
`--embedding-model nomic-embed-text` 與 `--embedding-cache /tmp/crop-vectors.sqlite`。

同時查詢施用量與分配率時，模型會分別選取來源紀錄。未取得引用的類別列在
`missing_requested_categories`，需補充的適用條件列在 `candidate_follow_up`。

逐一檢查所有作物的全文索引查詢與 SQLite 來源 ID 解析：

```bash
python3 src/evaluate_retrieval.py --all-crops
```
