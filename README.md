# 作物施肥手冊資料庫（來源校正版）

目前版本：`0.4.2`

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

它會建立只能查詢5個AI檢視表的 `maiagent_reader` 帳號，並在畫面顯示可貼入MaiAgent後台的connection string。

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

結構化施肥推薦目前先提供水稻試點（官方網頁表1至表7，共164筆欄位化紀錄），原始格線仍保留。
數值會帶來源表格、列欄位置及核對狀態；`pending_source_review` 代表尚未逐筆PDF核對，不能當作已核定推薦。
可查SQLite的 `v_fertilizer_recommendations`，或Supabase的 `fertilizer.v_agent_fertilizer_recommendations`。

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
SELECT crop_name, nutrient, stage, value_min, value_max, unit, conditions
FROM v_fertilizer_recommendations
WHERE web_id = 1 AND nutrient = 'P2O5'
  AND conditions->>'season' = '一期作';
```

## 重要限制

1. 網頁資料可能有轉錄錯誤。本版已針對6筆已知問題建立可追溯校正層，詳見 `docs/data_quality_report.md`。
2. 官方列表共有139筆一般作物；本專案依第七版目錄選出127筆，另將12筆排除紀錄列於 `excluded_site_entries.csv`。
3. 甘藷、甜柿、豆薯、洋蔥、毛豆的官方網頁原始內容仍採舊式格式；preferred layer 已補齊，原文則保留供核對。
4. 結構化推薦目前僅涵蓋水稻表1至表7，且仍待逐筆PDF核對；其他作物尚未正規化。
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
