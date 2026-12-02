# Local-LLM-Lab

本地 LLM 特異化訓練與評估系統，目標是維護 OB-SF V4 的本地 Multi-Agent：

- **Qwen 27.3B**（`awakenedsniper78/qwen3.8-coder:latest`）— Developer Agent
- **MiMo 9B**（`mimo-v2.6:9b-q4_K_M`）— QC Agent
- **Teacher**：Claude Code（出題、測試、錯誤分析、Agent 行為最佳化）

這個專案與 OB-SF 正式開發環境隔離：不讀寫 `D:\OB-SF`，不改 Ollama 全域設定，也不改 Codex／Claude Code 設定。

## 目前範圍

M0–M2：專案骨架、Student → Sandbox → Evaluator 閉環、自我修正實驗。進度與下一步見 [PROGRESS.md](PROGRESS.md)。

## 需求

| 項目 | 用途 |
|---|---|
| Python 3.10+（只用標準函式庫） | harness |
| Docker Desktop（WSL2 backend）＋ `node:22-alpine` | 執行模型產生的程式碼（無網路、唯讀、限記憶體與 CPU） |
| Ollama＋兩個 Student 模型 | 作答 |
| Node.js（選用） | 只用於 `validate-tasks --sandbox local` 和 harness 自測 |

第一次使用先執行：`docker pull node:22-alpine`

## 指令（PowerShell，在專案根目錄）

```powershell
python -m lab check-env                    # Docker、sandbox image、Ollama、模型 digest
python -m lab validate-tasks               # 每題：reference 必須 PASS，每個 mutant 必須被抓到
python -m lab m1 --student qwen            # M1：每題 k=5，結果寫入 runs\<run_id>\
python -m lab m1 --student mimo
python -m lab m2 --student qwen --from-run runs\<m1 run_id>   # M2：沿用 M1 的初次作答，只對失敗的嘗試做修正
python -m unittest discover -s tests -v    # harness 自測（假 Ollama，不產生模型結果）
.\scripts\run-m1-m2.ps1                     # 依序跑完上述流程（兩個模型序列執行）
```

## 判定規則

- **PASS** 的條件：測試實際執行完畢、exit code 為 0、沒有失敗，而且執行的測試數等於測試檔宣告的數量。
- **FAIL**：測試有執行，但有失敗或測試數不符。**NO_CODE**：回覆中沒有可用的程式碼區塊。**TIMEOUT**：超過時間上限。
- **ERROR／INFRA_ERROR**：sandbox 或 Ollama 等基礎設施出問題時會中止 run，不算模型成績。
- 模型產生的程式碼一律在 Docker sandbox 執行。`--allow-unsandboxed` 只作為明確的退路，結果會標成 `local-unsandboxed`。
- 隱藏測試的內容不會傳給 Student。`tasks/holdout` 預設封存，只有正式 benchmark 才能加 `--holdout-ok` 執行。
- 每次 run 都會記錄 git commit、harness 版本、Ollama 版本、模型 digest 與參數、sandbox image id、seed 和 prompt hash。
- 用 `runs/run.lock` 確保同一時間只有一個 run。每次 run 結束後，會以 `keep_alive=0` 卸載該模型（只對這次請求生效）。

## 目錄

```
configs/lab.json        Student、sampling、sandbox 設定
lab/                    harness（ollama_client, sandbox, evaluator, experiments, tasks, runlog, lock）
tasks/train/<id>/       task.json、test.cjs（隱藏測試）、reference.js、mutants/
tasks/holdout/          封存題（M5 建立）
runs/<run_id>/          meta.json、attempts.jsonl、summary.json、report.md（不進 git）
reports/                要保留的 benchmark 報告（進 git）
tests/                  harness 自測
```

## 題目格式

`task.json` 包含 `task_id`、`skill_id`、`difficulty`、`split`、`roles`、`instruction`（給 Student 看的唯一內容）、`contract`、`test_file`、`reference`、`mutants`、`limits`、`provenance`。新題目必須先通過 `validate-tasks`，才能加入題庫。
