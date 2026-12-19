# PR #3 · 定向修正報告

複審狀態 READY_FOR_TARGETED_DELTA_REVIEW。正式接受由 HH 在獨立複審後決定。

| 檢查點 | Commit | Tree |
|---|---|---|
| dot 審查基準 | `925c6ef2f8f1e7a45391eedda8236f765ace13f7` | `6af77187fa0c3284817fc806cfa9b90655725fa7` |
| 行為版本 | `46e860cb9e591ab9a09965a815bea52f9fea2d59` | `920a4b80c940af461ace9ab77e6f725be1c88357` |
| 最終受測版本 | `851e977c16cbd9daca8673a5d4f7a74cd85376b2` | `032c0851a57b87db788208658c484ef57d7df99a` |

文件版本的精確 head 與 tree 由 PR #3 及本機 Git checkpoint 核對。基準開工時工作樹乾淨，分支及樹與指定值一致。沿用 HH 的副機人工寫入權，副機未見 lease；這輪未移轉權限。

| Finding | 處置 |
|---|---|
| F-01 | IMPLEMENTED／VERIFIED。wrapper 綁定此次 M1 的 invocation 及回執 Run ID，傳遞 k。完成紀錄最後寫入並涵蓋 metadata、attempts、summary、report 的 SHA-256。M2 驗證路徑、Instance、student、模型、設定、任務、k、每筆 attempt 與完成證據。驗證後重用已讀取的記錄，明列來源。 |
| F-02 | VERIFIED。採文件與復原測試，原初始化語意維持。 |
| F-03 | IMPLEMENTED／VERIFIED。以 NUL 分隔的 porcelain v1 解析原始 bytes，有效輸出區分 clean 與 dirty。無效 HEAD、無法解讀的狀態、查詢失敗或逾時回報 unknown。 |

改動範圍為 `lab/__main__.py`、`lab/experiments.py`、`lab/runlog.py`、`scripts/run-m1-m2.ps1`、`tests/test_instance.py`、`tests/test_m1_handoff.py`、`docs/local-instance/SETUP.md` 及四份本輪審查文件。

請 duet 以 PR head 核對與最終受測版本間的文件差異，先重跑定向控制，再按驗證回執重跑適用回歸。重點是無後續副作用的來源拒絕、正常配對、同 Instance 歷史 replay 與 Windows 執行邊界。原始測試紀錄保留於本機，未包含於審查檔案。主機 RelayWatch、Q4D、PR #2、正式 Instance、封存資料、模型及訓練均未操作。

[控制矩陣](LLI-PR3-F01-Control-Matrix.md) · [原生驗證](LLI-PR3-Windows-Native-Verification.md) · [剩餘限制](LLI-PR3-Remaining-Limitations.md)
