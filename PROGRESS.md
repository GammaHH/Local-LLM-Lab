# PROGRESS

最後更新：2026-12-02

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
