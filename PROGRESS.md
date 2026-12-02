# PROGRESS

最後更新：2026-12-03

## 2026-12-03 本地訓練環境

- PASS：`ubuntu-24.04.5-wsl-amd64.wsl` 與官方 SHA-256 相符，從本機檔案離線安裝成功，`Ubuntu-24.04` 已確認為 WSL2。
- PASS：客體成功列舉 RTX 5060 Ti（16,311 MiB）。NVIDIA Windows 驅動 621.24，CUDA Driver API 13.5，`cuInit` 成功並列舉一個裝置。
- 已盤點：Python 3.12.3、glibc 2.39，缺 `ensurepip`、`pip`、`torch` 與 `nvcc`。PyTorch CUDA 張量測試待環境安裝。
- BLOCKED：無人值守沙箱拒絕 WSL 存取，預設 Linux 使用者仍待確認。原始日誌、精確雜湊與接續指令見 [WSL2 交接與實測紀錄](reports/wsl-20261203-handoff.md)。

## 2026-12-03 跨代理延續（Agent Bridge）

完整交接內容見 [跨代理交接](reports/20261203-cross-agent-handoff.md)。

- PASS：`bridge health`（broker 0.33.1，`recentErrors` 為空）與 `bridge usage_limits`。claude 用量 **59 %**、codex **31 %**，額度可可靠量測，尚未達 80 %／90 % 門檻。
- BLOCKED：`mcp__plugin_agent-bridge_bridge__peers - Permission for this action was denied by the Claude Code auto mode classifier. Reason: [Unsanctioned Communication].` `health` 與 `usage_limits` 經同樣的 hook 重寫後重送即成功，所以這是針對 peer 列舉的實際判定，不是 hook 問題。未擴權、未繞過分類器、未改用其他工具取得 peer 資料、未再次重試。
- **未委派任何任務**，三個各自成立的理由：`peers` 被阻擋就無法「驗證」目的端，而驗收條件要求驗證；剩餘工作沒有一項同時「未被阻擋且可委派」（全部是人工核准或依賴核准）；再 spawn 會在今天已被並行寫入破壞過的 worktree 上再加一個寫入者。
- 寫入權狀態為 **`PREPARED`，未釋放**：沒有可確認接手的目的端。
- 解除方式：為 `mcp__plugin_agent-bridge_bridge__peers` 新增權限規則，或離開 auto mode 由使用者核准。

## 2026-12-03 訓練可行性與 Docker（另一並行工作階段）

完整證據見 [TRAINING.md](TRAINING.md) 與 [agent-env/FINDINGS.md](agent-env/FINDINGS.md) §2026-12-03。

- PASS：兩個已部署模型都是量化 GGUF，**不能當作訓練 checkpoint**。以 `scripts/gguf_meta.py` 讀取 GGUF metadata 確認：MiMo 9B 為 `Q4_K_M`、MIT、base `Qwen/Qwen3.5-9B`；Qwen 27.3B 為 `IQ3_XXS`、Apache-2.0、base `Qwen/Qwen3.8-27B`，由 Unsloth 量化且 Ollama 端未宣告授權。
- PASS：16 GB VRAM 下 **9B QLoRA 可行（估計峰值約 8.5 GB）**，**27B 不可行（估計約 21 GB，公開資料下限 22–24 GB）**。因此 pilot 用 9B。
- **Docker 仍缺且確實必要**：`lab/sandbox.py` 只有 `docker` 與 `local-unsandboxed` 兩種模式，`lab/__main__.py` 不加 `--allow-unsandboxed` 就拒絕執行模型產生的程式碼。所以 M1／M2 在安裝 Docker 前無法推進。
- 新發現的限制：WSL 從客體**連不到 Windows 的 Ollama**（loopback 與 gateway `172.26.176.1` 皆 HTTP `000`，Ollama 只綁 `127.0.0.1:11434`）。建議在 `~/.wslconfig` 設 `networkingMode=mirrored`，尚未套用。
- 新發現的限制：WSL 虛擬磁碟在 C:，**C: 只剩 134.7 GB**；客體回報的 955 GB 是稀疏檔假象。Hugging Face cache 應放 D:（尚餘 437 GB）。
- 尚未執行：沒有下載任何 checkpoint、沒有安裝任何框架、沒有開始訓練。全部等待 [TRAINING.md](TRAINING.md) §Phase 6 的核准。

## 狀態總覽

| 里程碑 | 狀態 | 依據 |
|---|---|---|
| M0 專案骨架與版本管理 | ✅ 完成 | git commit「M0: project skeleton」 |
| M1 Student → Sandbox → Evaluator 閉環 | 🟡 程式完成，**尚未用真實模型執行** | harness 自測 11/11；兩題的 reference 與 10 個 mutant 皆通過驗證（local 模式） |
| M2 雙模型自我修正 | 🟡 程式完成，**尚未用真實模型執行** | 已用假 Ollama 驗證流程 |
| M3–M8 | ⬜ 未開始 | |
| E0（Phase 4 smoke） | ⬜ 未開始；M1 完成後可並行 | |

> M1／M2 必須在本機 Docker＋Ollama 上實際執行，產生 `runs/` 的結果之後，才能標成完成。到目前為止，所有驗證都只針對 harness，**沒有任何模型成績**。

## 已驗證（雲端工作區，Linux，node 22，沒有 Docker 和 Ollama）

- `python -m lab validate-tasks --sandbox local`
  - `js.core-0001`：reference 10/10 PASS；5 個 mutant 全部被抓到
  - `graph.batch-0001`：reference 11/11 PASS；5 個 mutant 全部被抓到
- `python -m unittest discover -s tests`：11 tests OK（含假 Ollama 的 M2 端到端流程、缺模型時回報 INFRA_ERROR、sandbox 錯誤不會被判為 PASS）
- `python -m lab check-env`：在沒有 Docker 和 Ollama 的環境下，正確回報 `ready: false`

## 尚未驗證（只能在本機做）

- Windows 上的 Docker volume 掛載與 `--user node` 唯讀執行
- 對真實 Ollama 的 `/api/chat`、`/api/show`，以及 `keep_alive=0` 卸載
- Windows 上的 `msvcrt` run lock

## 下一步（本機執行，可中斷後接續）

1. `docker pull node:22-alpine`，然後執行 `python -m lab check-env`，要看到 `ready: true`
2. `python -m lab validate-tasks`（docker 模式），確認 sandbox 內的判定與 local 模式一致
3. `python -m lab m1 --student qwen`，再跑 `python -m lab m1 --student mimo`（序列執行）
4. `python -m lab m2 --student <s> --from-run runs\<該模型的 m1 run>`
5. 把 `runs\*\report.md` 複製到 `reports\`，填入下方的「實測紀錄」，然後 commit「M1: …」「M2: …」

也可以直接執行 `.\scripts\run-m1-m2.ps1` 完成步驟 1–4。

## 已知限制與風險

- 這兩題偏簡單，強模型可能全部一次通過，M2 就沒有失敗的嘗試可以修正（報告會註明）。M3 要加入 OB-SF 的真實 bug 題。
- Qwen 的 Modelfile 預設 `num_ctx=125000`、thinking 開啟。harness 不覆寫這些設定，只傳 `seed`，所以延遲包含 thinking 時間。
- 兩個 Student 用同一個 system prompt，以便公平比較。角色專屬的 prompt 屬於 M6–M7 的 Agent-level Adaptation。

## 實測紀錄

（M1／M2 實際執行後填入：run_id、模型 digest、pass@1、pass@5、平均延遲、自我修正 fix rate）

## 決策紀錄

- 2026-12-02：Teacher 用 Claude Code；sandbox 優先用 Docker；兩個模型序列執行；先完成 M0–M5，E0 在 M1 後並行；Phase 4 的研究暫時凍結。
