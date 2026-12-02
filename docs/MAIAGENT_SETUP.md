# MaiAgent Text-to-SQL串接指南

本文件供完成Supabase部署後使用。目前部署階段不需要進行MaiAgent設定。

## 0. 產生唯讀connection string

在專案根目錄執行：

```powershell
.\scripts\prepare_maiagent_connection.ps1
```

輸入一組至少20字元、不同於Supabase管理員密碼的新密碼。程式會建立唯讀角色，並在PowerShell顯示完整connection string。該字串只供貼入MaiAgent後台，不要寫入程式碼或上傳GitHub。

## 1. 在MaiAgent新增SQL資料庫

到MaiAgent的SQL資料庫／Text-to-SQL管理頁面新增PostgreSQL連線；若後台接受完整URI，直接貼入前一步產生的connection string即可。

| MaiAgent欄位 | 填入內容 |
|---|---|
| 資料庫類型 | PostgreSQL |
| Host | Supabase Connect頁面的Session pooler host |
| Port | `5432` |
| Database | `postgres` |
| Username | `maiagent_reader.PROJECT_REF` |
| Password | 執行連線準備腳本時輸入的唯讀密碼 |
| SSL | Require／啟用 |
| Schema | `fertilizer`（若有此欄位） |

不要把Supabase管理員 `postgres.PROJECT_REF` 帳號或service-role key交給MaiAgent。

若MaiAgent只接受完整URI，可組成：

```text
postgresql://maiagent_reader.PROJECT_REF:唯讀密碼@POOLER_HOST:5432/postgres?sslmode=require
```

## 2. 只勾選／開放這4個檢視表

- `v_agent_categories`：12類作物及數量。
- `v_agent_crop_knowledge`：作物、栽培、土壤、施肥與來源狀態。
- `v_agent_fertilizer_tables`：施肥表格；`grid`為JSON，`table_text`為可搜尋文字。
- `v_agent_data_quality`：網頁與PDF差異及處理方式。

`maiagent_reader`沒有INSERT、UPDATE、DELETE、CREATE或底層原始表權限；即使Text-to-SQL產生錯誤的寫入語句，也無法改動資料。

## 3. 建議放入MaiAgent的資料庫說明

```text
此資料庫為農業部農糧署《作物施肥手冊（增修七版）》資料，共12類、127種作物。
主要使用 fertilizer.v_agent_crop_knowledge 查詢栽培要點、土壤適應性和施肥要點；
使用 fertilizer.v_agent_fertilizer_tables 查詢施肥推薦表；
使用 fertilizer.v_agent_data_quality 判斷來源差異。
中文搜尋使用 ILIKE，例如 crop_name ILIKE '%毛豆%'。
回答施肥量時必須同時回報單位、施肥時期、作物名稱及資料來源。
review_status='pdf_verified' 代表已對照PDF；web_extracted僅代表官方網頁擷取完成。
不得將空白欄位推測為0，不得自行補造手冊未記載的數值。
```

## 4. 測試問題與預期查詢方向

### 問題一

> 毛豆的土壤適應性與施肥要點是什麼？

應查 `v_agent_crop_knowledge`，條件為 `crop_name ILIKE '%毛豆%'`。

### 問題二

> 洋蔥的氮、磷酐、氧化鉀推薦量與分配率是多少？

應查 `v_agent_fertilizer_tables`，並讀取PDF校正來源的 `grid`。

### 問題三

> 哪些資料已經過PDF核對？

應查 `v_agent_data_quality` 或 `review_status='pdf_verified'`。

## 5. 目前資料限制

施肥表沿用手冊原始格線，尚未把127種作物全部轉成一致的「肥料元素、最低量、最高量、時期、分配率」正規化欄位。因此Text-to-SQL可以準確找到作物及表格，但不適合直接做全作物數值排名或統計比較。若下一階段要進行N、P2O5、K2O跨作物分析，應再建立正規化的 `fertilizer_recommendations` 表，而不是要求LLM臨時解析JSON。
