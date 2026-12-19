# Local Lab Instance 設計

每部電腦保留自己的設定、實驗紀錄和執行鎖。Git 分享程式碼及可攜式範本。Instance ID 僅供本機追溯，不能代表使用者、授予模型操作權或移轉 Repository 寫入權。寫入權仍依 CLAUDE.md、既有本機 lease 與 HH 的跨機交接管理。

## 元件與資料流

1. `lab.config` 載入既有 Harness 設定，另行解析 Instance。版本 1 支援 cpu-first。模型、取樣與 endpoint 沿用 Harness 的 `--config`，避免重複定義。路徑解析沿用既有 Paths 工具對無法解析位置明確回報的原則。
2. `lab.environment` 沿用環境清單的逐項探測概念，只讀本機資訊。Windows 透過登錄檔顯示驅動及 CPU 名稱，系統 API 取得 RAM。非 Windows 使用 OS 可用的記憶體資訊，GPU 可維持 UNVERIFIED。只回報實際執行的 Python 版本，其他工具只解析執行檔，不啟動服務。既有模型用戶端、check-env 及 Q4D 監測門檻維持原狀。
3. M1/M2 CLI 先確認 Instance 完整，再用 `lab.lock.RunLock` 取得資源鎖。直接呼叫內部實驗函式不會自動取得 CLI 鎖。RunLog 用時間、種類、student 與隨機後綴建立新目錄，拒絕撞名。JSON 獨占新建，attempts 逐筆 flush 和 fsync。M1 可用 `--print-run-path` 在成功時輸出最後一行 JSON，PowerShell 包裝程式只接收該次結果。
4. 實驗 metadata 保留 Git commit、clean/dirty/unknown、時間、硬體、Harness 與 Runtime 版本。設定 SHA-256 計算對象為版本、profile 及排序後的 Harness JSON，排除頂層底線欄位。儲存位置、UUID、時間及硬體不進入該雜湊。比較實驗需另核對任務、k、seed、實際選項、模型 digest、來源與環境。雜湊不能保證模型輸出逐位相同。

## LLI-R1 互斥範圍

同一 OS 使用者、穩定的本機使用者目錄、相同平台與相容版本，共用 `local-llm-lab-locks/model.run.lock`。Windows 位於使用者目錄的 AppData/Local，macOS 位於 Library/Application Support，其他平台位於 .local/state。鎖與分支、Instance、LLMLAB_HOME 無關。Windows 沿用 msvcrt，Unix 沿用 flock。持有狀態由 OS 決定，鎖檔存在不代表忙碌，禁止透過刪除鎖檔解鎖。

舊版本只鎖 checkout 的 `runs/run.lock`。已觀測兩種位置可同時取得鎖。**切換前須確認舊執行已停止，同機禁止混用新舊版並行工作。** 不同 OS 使用者、變更使用者目錄、Windows 與 WSL、不同機器未驗證互斥。外部模型程序、Q4D 及未參與協定的腳本不受保護。

## LLI-R2 與 R3

Relay、Q4D、訓練與資料集流程保持原樣。無集中服務、跨機鎖、權限擴張或自動遷移。使用者須信任本機 Python、Git、檔案系統與 checkout。路徑檢查拒絕可見的連結、reparse point、根目錄交疊與 Repository 內寫入。無法防禦其他程序在檢查後置換路徑，也不保證識別所有平台掛載與別名。這些檢查不構成 OS sandbox。

完整清單、RunLog、私人路徑、UUID、診斷原文均留在本機。公開摘要從固定工具名稱及狀態列舉重建，只附 schema、初始化布林值與 GPU 狀態。禁止直接發布原始物件、命令輸出或歷史紀錄。
