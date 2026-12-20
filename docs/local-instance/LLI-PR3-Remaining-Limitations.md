# PR #3 · 剩餘驗收限制

- F-02 採文件與復原測試。暫時 data／adapter override 仍只建立當次目錄。移除覆寫後，同一 Home 重跑 instance-init 可補齊預設目錄並保留 UUID 及既有資料。
- M1 完成紀錄使用本機呼叫識別碼及 SHA-256 驗證檔案一致性。假設工作目錄由信任的本機帳戶控制。能同時重寫完整來源及完成紀錄的寫入者不在威脅模型。沒有簽章、遠端信任或跨機授權。
- 歷史 replay 限同一 Instance training harness 的新版完成紀錄。舊格式及不在 Instance experiments 直屬目錄的來源會拒絕。維持舊紀錄原樣。
- 缺失或不符的來源先於 client 及實驗目錄拒絕。已安裝模型 digest 的一致性判斷需要連線讀取 metadata，會在建立 M2 紀錄與發送 chat 前完成。真實模型服務、本機模型替換競態及跨機重播均 NOT RUN。
- 原生 Windows symlink 建立缺少權限，BLOCKED。其路徑型別測試與儲存 PermissionError 使用故障注入。原生 junction 已測。未變更 ACL。
- 舊版與新版鎖各自可取得。部署前由 HH 確認舊工作與外部 Runtime 停止，同機禁止混跑。完整確認程序見[部署與復原](SETUP.md)。跨使用者、跨 WSL 及跨機互斥均 NOT RUN。
- 既有回歸依 LLI 適用範圍選擇，保留訓練、資料、封存與真實模型限制。正式放行由 HH 決定。
