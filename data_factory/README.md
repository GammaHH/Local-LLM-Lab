# Data Factory · DF-0

Data Factory 與 Lab 共用版本管理，題庫與稽核結果保存在 repository 外。以下命令在 repository 根目錄執行，使用 Python 3.12 標準函式庫。

## b09 凍結副本

```sh
python data_factory/audit_b09.py /private/b09-dataset.zip > /private/b09-audit.json
```

工具唯讀處理原版 ZIP，不執行題庫程式碼。核對內附 SHA-256 清單、領域 manifest、Benchmark 三個版本、分割數量、必要欄位及唯一 ID。內附雜湊只能驗證包內一致性。跨機比對時另以保管端紀錄核對 ZIP SHA-256。

- 依路徑及隔離狀態辨識 quarantine，保留原始標籤。rejected 單獨計數。
- 僅 train 可作訓練候選。validation 供開發，test 和 benchmark 禁止回流訓練。
- 檢查 concept_group 及去除首尾空白的 instruction、input 組合。跨分割命中時輸出報告並以非零狀態結束。結構或雜湊錯誤會直接中止。
- cross_split_families 記錄同領域案例家族的跨分割組數，須另行複核。退出碼 0 只代表上述自動檢查通過。未檢測語意近似或重跑舊驗證器。

## Lab 既有題目

```sh
python data_factory/inventory.py f7276bb02ec5d7e953bf22867b46295029732a31
python data_factory/check_mutants.py
python -m unittest discover -s tests -p test_benchmark_v3.py
```

inventory.json 記錄指定 Git 快照的 3 個雙角色工程任務及 V2、V3 基準入口，獨立於 b09 計數。V2 依賴外部工作樹。V3 的 18 項 fixture 與評分器測試通過，尚未執行模型推論。

check_mutants.py 在本機執行已審查的 JavaScript，沒有沙箱，限可信任的 Lab 副本。Node v24.22.3 實測如下。

|任務|參考解通過測試|測試攔截變體|
|---|---:|---:|
|graph.batch-0001|11/11|5/5|
|js.core-0001|10/10|5/5|
|vault.shortfall-0001|10/10|4/4|

原 validate-tasks 將變體搬到 solution.js 後，vault 的四個變體無法載入 ../reference.js，造成假陽性。獨立複核保留原目錄，以入口轉載變體，要求測試名稱及數量與參考解一致。原驗證器未修改。
