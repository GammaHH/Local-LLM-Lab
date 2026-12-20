# Local Lab Instance 部署與復原

在已授權使用的 checkout 根目錄，使用 Python 3.10 以上與標準函式庫。先執行唯讀盤點。加上 `-B` 可避免 Python 寫入 bytecode 快取。

```powershell
python -B -m lab instance-info --public
```

未初始化仍可成功。省略 `--public` 時包含私人路徑，請勿貼到公開服務。此命令不啟動模型、不下載、不建立 Instance。原有 `check-env` 會檢查 Docker 與 Ollama，兩者用途不同。

| 狀態 | 解讀 |
|---|---|
| PRESENT | 找到執行檔、目錄或顯示驅動登錄資料 |
| AVAILABLE | 已直接確認對應功能，例如目前執行的 Python |
| UNAVAILABLE | 在本次搜尋範圍未找到 |
| UNVERIFIED | 未驗證可寫性、服務或硬體就緒 |
| BLOCKED | 探測失敗或設定不安全。設定及儲存錯誤可使 CLI 回傳 2 |

## 本機初始化

Windows 預設使用 `%LOCALAPPDATA%\Local-LLM-Lab`，macOS 使用 `~/Library/Application Support/Local-LLM-Lab`，其他平台使用 `$XDG_STATE_HOME/local-llm-lab` 或 `~/.local/state/local-llm-lab`。指定位置應為使用者專用的本機目錄，檔案系統須支援 hard link。避免同步資料夾、網路磁碟與任何 Git 工作樹。

```powershell
# 如需自訂位置，僅設定目前 PowerShell 工作階段
$env:LLMLAB_HOME = Join-Path $env:LOCALAPPDATA 'Local-LLM-Lab'
python -B -m lab instance-init --public
python -B -m lab instance-info --save --public
```

第二條命令明確建立 Instance。最後一條另存完整私人清單，螢幕只印白名單摘要。初始化產生本機 UUID v4，重跑保留有效設定並補齊缺失目錄。[範本](../../configs/instance.example.json) 的 ID 是說明文字，請勿直接複製作為正式檔案。

解析順序為 CLI `--home`、`--data-root`、`--adapter-root`，其次是 `LLMLAB_HOME`、`LLMLAB_DATA_ROOT`、`LLMLAB_ADAPTER_ROOT`，再讀本機 instance.json 的 roots 與可攜預設值。CLI 與環境覆寫須為絕對路徑，只對當次生效。設定檔內的相對位置以 Home 為基準。要永久調整，先備份並編輯本機 roots，再重跑初始化。不要改動 ID。既有訓練指令並未接入此設定。

| 預設相對路徑 | 用途 |
|---|---|
| environment/manifests | 每次明確保存的清單 |
| experiments | 新 M1/M2 結果 |
| logs、artifacts | 本機診斷與輸出預留位置 |
| models、data、adapters | 預留空間，不搬移、下載或啟用任何內容 |

首次初始化若帶入暫時的 data 或 adapter override，只會補齊當次解析的目錄。移除覆寫後，先用 instance-info 確認預設位置，再以相同 Home 重跑 instance-init 補齊目錄。原設定、UUID 及原資料仍保留。

## M1 與 M2 配對

PowerShell 包裝程式為每次 M1 指定獨立呼叫識別碼。成功回執須對應該次識別碼與 Run ID。M2 在讀取已完成證據與完整 attempts 後，才查詢現有模型 digest。來源驗證錯誤回傳 3，並印出 M1_SOURCE_REJECTED 與原因代碼。

可用 M2 的 --from-run 明確指定目前 Instance experiments 根目錄下、具有新版 completion.json 的完整 M1 絕對路徑。這是歷史 replay，仍須符合目前 student、模型、設定、任務及 k。舊格式缺少此完成證據，會保留原目錄並拒絕 replay。

## 同機版本切換確認

1. 用版本及工作目錄確認預計停用的舊版，查明從舊 checkout、包裝程式或外部 Runtime 啟動的同資源工作。
2. 由各持有者透過既有程序管理方式正常結束工作，再確認程序及正在進行的實驗皆已停止。若有無法辨識或確認的程序，延後切換。
3. 保留原鎖與歷史紀錄。兩把鎖各自能取得，版本切換不能靠其中一把鎖判定另一版已停止。由 HH 確認同機不會並行後，才按正常部署流程選用新版。

## 復原

1. 暫停該機使用此設定的工作，保留原設定及所有失敗紀錄。遇到鎖衝突時先確認持有者，勿刪鎖或終止其他程序。
2. 設定毀損時保留原件，從同機備份還原有效的 instance.json。未完成初始化留下的暫存檔不作為正式設定。若無法確認原身分，請保留舊 Home，另選空目錄重新初始化。
3. 先用 instance-info 核對位置。缺少目錄時執行 instance-init。遇到拒絕存取、重疊或重新導向時，修正本機設定，避免降級到工作樹。
4. 舊實驗仍可透過既有明確路徑讀取。新 M1/M2 須先初始化。舊版與新版鎖互不相通，詳見[邊界](ARCHITECTURE.md)。本流程不授權推論或訓練。
