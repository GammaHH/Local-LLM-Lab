# LLI 獨立複核指南

基準 `cc70398028120261bb0a1564ce310da7b9858a17`。功能與測試版本 `6b323796d66e004f9c965b64e4129b2c91a17b48`。後續文件與說明範本不參與程式載入。複核時先對照 Draft PR head 與下列版本間的差異，確認執行輸入相同。

## Windows 驗證

PowerShell 7、Python 3.12.10、Windows x64。本輪以獨立前景程序執行，stdout、stderr 分開保存於本機忽略的 runs 下。先前沙箱暫存目錄拒絕存取的執行已保留，273 項、4 failures、95 errors、exit 1。改用原生 Windows，同一基準程式與測試選擇未變。

從各自版本的根目錄執行適用指令。先依 CLAUDE.md 完成 V2 語法檢查。下方列出測試程序實際參數，基準與候選各自執行一次。不要從其他寫入者的工作樹切換版本。

```powershell
pwsh -NoProfile -File agent-env/scripts/Test-V2Syntax.ps1
. ./agent-env/lib/Preamble.ps1
$env:PYTHONPATH = "$PWD\tests"
$env:PYTHONUTF8 = '1'
# baseline
python -B -m unittest -v test_benchmark_v3 test_harness.ExtractTests test_harness.EvaluatorTests test_llamacpp_client test_ownership test_quota_relay test_relay_acceptance test_relay_infra test_resource_guard test_roundtrip test_stop_gate
# candidate
python -B -m unittest -v test_benchmark_v3 test_harness.ExtractTests test_harness.EvaluatorTests test_llamacpp_client test_ownership test_quota_relay test_relay_acceptance test_relay_infra test_resource_guard test_roundtrip test_stop_gate test_instance
```

| 測量 | 結果 | Exit |
|---|---|---|
| V2 syntax | 12 個檔案，0 errors | 0 |
| 原生 baseline | 273 passed，0 skipped，3.335 s | 0 |
| 原生 candidate | 302 discovered，301 passed，1 skipped，6.873 s | 0 |

不執行 dataset_builder、training 測試及使用 tasks/train 執行 JavaScript 的 LocalRunnerTests、FakeEndToEndTests。這些超出本輪資料及模型相關範圍。其餘適用模組包含隔離的模擬 HTTP 用戶端測試。離線限制針對 instance-info，並未宣稱整套 unittest 均無 loopback 連線。

原始 stderr SHA-256 僅供對照該次本機紀錄，重新執行會受時間影響。

- baseline `9d04e221b7d7b721ee0c668c30c762e73346b6459af158664781572c90ae7386`
- candidate `39550df8cd26bf6c26619b4382f3a69be69cb47383f4bc4258f897892b4d5d8a`

## 控制矩陣

對照 [tests/test_instance.py](../../tests/test_instance.py)，共 29 項新增測試。

| 類別 | 實際觀察 | 判定 |
|---|---|---|
| Configuration | 版本、型別、非法 UUID、重複鍵、無效 JSON、超長檔案、無效覆寫均拒絕。重跑保留內容和修改時間 | PASS |
| 儲存 | 跨目錄、重疊、其他 checkout、Repository、無效相對根、缺失目錄與失敗發布均受控 | PASS |
| 存取權限 | 注入 PermissionError，CLI 拒絕寫入。未變更實機 ACL | PARTIAL |
| 重新導向 | 原生 Windows junction 拒絕。模擬 symlink 屬性拒絕。原生 symlink 建立未獲 OS 允許 | PARTIAL |
| Discovery | 真實 CLI 在隔離暫存目錄初始化兩次。模擬無 GPU、無執行檔及禁止 socket。Git timeout、錯誤及無效回應保留 unknown | PASS |
| Locking | 兩份模組副本、不同 Home、同一隔離使用者目錄，第二程序遭拒。異常退出 17 後可重新取得。無效鎖拒絕 | PASS |
| LLI-R1 | 持有舊位置鎖時仍能取得新鎖。以舊位置模擬，不宣稱已跑過舊 checkout | FAIL 混用互斥，禁止並行 |
| Logs | 重複 Run ID、重複 JSON、跳脫被拒。空任務模擬實驗保存 metadata。真實 PowerShell wrapper 搭配隔離 stub 驗證含空格、中文與括號路徑 | PASS |
| LLI-R2 | 檢查基準至候選的改檔清單，Q4D、Relay、ownership、資源保護、資料及訓練模組無變更。未操作主機 | PASS 靜態範圍 |
| LLI-R3 | 合成私人值注入巢狀 metadata 與狀態欄位，公開輸出未保留路徑、UUID、原始物件或任意字串 | PASS |

在 `03a0add1974f4aae4e5432157256384f41871d66` 連續兩次執行 `python -B -m lab instance-info`，exit 0，均為 clean、UNINITIALIZED。預設設定 SHA-256 均為 `f3c3876fbdd63089badfdee6b2bac2b5eda5bffc197906260e98032312be0c06`。後續 wrapper 修改未變更雜湊演算法。此證據限設定識別，沒有進行模型實驗。

## dot 複核重點

確認上述限制可接受，尤其是舊版隔離、原生 symlink、權限故障、公開輸出和初始化遷移。實機跨電腦、不同使用者、WSL 與外部 Runtime 不在已驗證範圍。獨立複核前不得合併。
