# PR #3 · F-01 控制矩陣

在審查基準 `925c6ef2f8f1e7a45391eedda8236f765ace13f7` 以暫存目錄重現兩項缺陷。PowerShell stub 回傳歷史 INCOMPLETE 目錄時，wrapper exit 0 且執行 M2 stub。Python mock 只供應一筆別的 student 的 attempt，k=3 時仍得到 COMPLETED、新建 M2 目錄並建立一次 client。原始重現腳本及 stdout、stderr 留在本機 before-fix 回執目錄。

修正後以 `tests/test_m1_handoff.py` 及 `tests/test_instance.py` 驗證。CLI 負向案例共同檢查 exit 3、公開原因碼、M2 目錄集合不變、來源檔逐位元組不變及零 chat／unload。wrapper 負向案例檢查非零退出、M2 stub 未被呼叫、來源檔未變。除了 NC-08 安裝模型 digest 比對，其餘負向案例皆為零 client 建立、零 Runtime 查詢。

| 控制 | 觀察 | 狀態 |
|---|---|---|
| NC-01 正常配對 | 成功重用完整三筆 attempts，M2 記錄 paired provenance | VERIFIED |
| NC-02 歷史完成結果冒充本次 | wrapper 拒絕舊識別碼，Python 拒絕不符的來源 invocation | VERIFIED |
| NC-03 歷史未完成 | 重新計算檔案雜湊後仍因來源狀態被拒 | VERIFIED |
| NC-04 本次失敗、上次成功 | 即使 stdout 含貌似有效的回執，exit 17 的 M1 不能觸發 M2 | VERIFIED |
| NC-05 回執 Run ID 不符 | wrapper 拒絕目錄名不符，Python 另拒絕配對 ID 不符 | VERIFIED |
| NC-06 Instance | 模擬不同 Instance 被拒 | VERIFIED |
| NC-07 Student | 模擬不同 Student 被拒 | VERIFIED |
| NC-08 模型及設定 | 名稱、設定、缺失可信 digest 被拒。模擬已安裝 digest 漂移在唯讀 metadata 查詢後拒絕，無推論、無卸載 | VERIFIED |
| NC-09 任務 | 任務集合不符被拒，各筆 attempt 另比對 prompt 及測試檔雜湊 | VERIFIED |
| NC-10 k | 來源 k 和 M2 要求不符被拒 | VERIFIED |
| NC-11 k=3 只有一筆 | 被拒 | VERIFIED |
| NC-12 缺失、重複或額外 | 數量及識別矩陣控制均拒絕 | VERIFIED |
| NC-13 損壞或截斷 | 檔案雜湊、缺少終止換行及無效 JSON 被拒 | VERIFIED |
| NC-14 路徑與 metadata | metadata Run ID 與目錄不同被拒 | VERIFIED |
| NC-15 部分完成 | 完成證據缺失或寫到一半被拒 | VERIFIED |
| NC-16 空格、中文、括號 | Windows PowerShell stub 及 Python 暫存路徑皆通過 | VERIFIED |
| NC-17 明確歷史 replay | 完整新版來源成功，M2 記錄 historical provenance | VERIFIED |
