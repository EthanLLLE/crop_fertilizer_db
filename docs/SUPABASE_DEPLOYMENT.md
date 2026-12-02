# Supabase免費版部署指南（Windows）

本方案只使用Supabase免費PostgreSQL，不另架API或MCP Server。GitHub保存程式、資料和重建工具；Supabase保存可供MaiAgent查詢的線上資料庫。

## 0. 免費方案邊界

- 本專案資料量遠低於免費版500 MB資料庫額度。
- 免費專案連續一週沒有活動可能被暫停。
- 免費版沒有自動備份；本專案的GitHub資料與匯入程式即為可重建備份。
- MaiAgent本身的帳號或功能授權不包含在Supabase免費額度內。

## 1. 建立Supabase專案

1. 登入 <https://supabase.com/dashboard>，建立新專案。
2. 專案名稱建議使用 `crop-fertilizer-handbook`。
3. Region選東京或新加坡等鄰近地區。
4. 產生並保存高強度的管理密碼。
5. 建立完成後點選 **Connect**，選擇 **Session pooler**。
6. 複製URI。Windows及多數外部SaaS環境使用Session pooler較不易遇到IPv6限制。

## 1.1 確認Windows已安裝Python

在PowerShell執行：

```powershell
py -3 --version
```

若能看到 `Python 3.x.x` 即可繼續。若顯示找不到Python，請從Python官方網站安裝Windows版Python；安裝完成後關閉並重新開啟PowerShell，再測試一次。部署腳本會優先使用Windows的 `py` 啟動器，其次才使用 `python` 指令。

## 2. 設定本機密碼

在專案根目錄的PowerShell執行：

```powershell
Copy-Item .env.example .env
notepad .env
```

將 `.env` 改為實際資訊：

```env
DATABASE_URL=postgresql://postgres.PROJECT_REF:管理密碼@POOLER_HOST:5432/postgres?sslmode=require
```

`.env` 已被Git忽略，不可上傳GitHub、寄信或貼進公開對話。

## 3. 一鍵部署

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\deploy_supabase.ps1
```

部署程式會：

1. 建立Python虛擬環境並安裝套件。
2. 建立私有 `fertilizer` schema。
3. 匯入12類、127筆作物、158個原始表與159個優先表。
4. 驗證6筆PDF校正紀錄及所有核心段落。

再次執行會清空並重匯本專案的 `fertilizer` 資料；不會動到Supabase其他schema。

## 4. 驗收

在Supabase SQL Editor貼上 `database/verify.sql`。預期結果：

| 檢查 | 預期 |
|---|---:|
| publications | 1 |
| categories | 12 |
| crops | 127 |
| source tables | 158 |
| preferred tables | 159 |
| structured recommendations | 3242 (123 entries) |
| cultivation recommendations | 592 (127 entries) |
| PDF verified | 6 |
| incomplete crops | 0 |

## 5. 常見錯誤

- `Python was not found`：尚未安裝Python，或安裝後尚未重開PowerShell。先執行 `py -3 --version` 確認。
- `password authentication failed`：重設Supabase資料庫密碼，並確認URI中的特殊字元已做URL編碼。
- `Network is unreachable`：不要使用僅IPv6的Direct connection，改複製Session pooler。
- `project is paused`：到Supabase Dashboard恢復免費專案，再重新測試。
- MaiAgent可連線但看不到表：確認使用者名稱是 `maiagent_reader.PROJECT_REF`，且schema/search path為 `fertilizer`。

## 6. 稍後準備MaiAgent連線

Supabase資料驗收完成後，才執行：

```powershell
.\scripts\prepare_maiagent_connection.ps1
```

系統會要求您輸入一組至少20字元的新密碼，建立唯讀角色，並在PowerShell顯示完整connection string。將該字串複製到MaiAgent後台即可；不要使用Supabase管理員connection string。
