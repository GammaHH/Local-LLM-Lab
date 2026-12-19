# PR #3 · 原生 Windows 驗證回執

Windows NT 10.0.26100.0，Python 3.12.10，PowerShell 7.7.0。時間為 UTC+08:00。stdout、stderr 原檔僅在本機保存。

| 執行 | Commit / tree | 開始 → 結束 | Exit 和結果 |
|---|---|---|---|
| Before-fix 合成重現 | `925c6ef2f8f1e7a45391eedda8236f765ace13f7` / `6af77187fa0c3284817fc806cfa9b90655725fa7` | 2026-12-19 20:58:13.238 → 20:58:13.970 | 0，兩個缺陷均重現 |
| V2 syntax | `851e977c16cbd9daca8673a5d4f7a74cd85376b2` / `032c0851a57b87db788208658c484ef57d7df99a` | 2026-12-19 21:05:41.120 → 21:05:41.753 | 0，12 檔案 PASS |
| 適用回歸 | 同上 | 2026-12-19 21:05:41.854 → 21:05:56.393 | 0，317 項，316 PASS、0 FAIL、1 SKIP |

| 執行 | stdout SHA-256 | stderr SHA-256 |
|---|---|---|
| Before-fix | `716b1e0db932bf1e2fe64fa4c481cf0339c0fdd4834c2c3f4fe591392f9344d5` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| V2 syntax | `f6da31cc8d0ee6348c789d50c2491a4474c889585b3c2a45c0abf1f86e6d4f12` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| 適用回歸 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `f449e3bd345e7a6bc991327d0a4c5fcfb9be196a26580f0a2967a263aebd9133` |

執行選擇為既有 273 共用測試、29 個 Instance 測試、1 個新增的覆寫復原測試及 14 個定向案例。不讀取封存內容，不執行資料集、訓練或實際模型。測試命令從對應版本根目錄執行。

```powershell
pwsh -NoProfile -File agent-env/scripts/Test-V2Syntax.ps1
. ./agent-env/lib/Preamble.ps1
$env:PYTHONPATH = "$PWD\tests"
$env:PYTHONUTF8 = '1'
python -B -m unittest -v test_benchmark_v3 test_harness.ExtractTests test_harness.EvaluatorTests test_llamacpp_client test_ownership test_quota_relay test_relay_acceptance test_relay_infra test_resource_guard test_roundtrip test_stop_gate test_instance test_m1_handoff
```

Before-fix 指令為 `python -B <本機回執目錄>/before.py`，從審查基準根目錄執行，令 Python 搜尋路徑包含審查版本。該腳本只使用暫存 stub 與 mock，exit 0 表示成功重現缺陷。請參閱[控制矩陣](LLI-PR3-F01-Control-Matrix.md)。

| 控制 | 證據 |
|---|---|
| W01–W03 | 真實 PowerShell wrapper 搭配 stub、Python CLI 搭配 mock client、原生特殊名稱跨程序傳遞 |
| W04–W05 | 原生 Windows msvcrt，兩程序競爭、異常退出及再次取得通過 |
| W06 | 原生 Windows junction 拒絕通過 |
| W07 | PermissionError 故障注入通過。實機 ACL NOT RUN |
| 原生 symlink | BLOCKED。Windows 未允許測試建立該連結。連結屬性故障注入通過 |

早期回歸隔離 Git fixture 出現 Windows 環境還原後缺少空值 Git 變數的測試失敗。原始兩次失敗回執保留。最終受測版本明確從 Python 的環境映射傳給 Git 子程序，保留空值設定。沒有改動 Git 權限、hooks 或主機政策。
