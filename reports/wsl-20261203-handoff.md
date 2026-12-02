# WSL2 本地訓練環境交接

日期：2026-12-03（Asia/Taipei）

| 驗收 | 實測 |
| --- | --- |
| 映像與官方 SHA-256 | **PASS**。`D:\Downloads\ubuntu-24.04.5-wsl-amd64.wsl`，388,975,696 bytes。實測與官方值均為 `bb415d824822c4b878125729af451a5d18fb13d1cf5cbed9a7393ad64ac6039e`。[Canonical SHA256SUMS](https://releases.ubuntu.com/24.04.5/SHA256SUMS) |
| Ubuntu 離線安裝 | **PASS**。`wsl.exe --install --from-file D:\Downloads\ubuntu-24.04.5-wsl-amd64.wsl --no-launch` 執行完成，退出碼 0，輸出確認已註冊 `Ubuntu-24.04`。 |
| WSL2 | **PASS**。`wsl.exe --list --verbose` 顯示 `Ubuntu-24.04`、VERSION `2`。Windows 25H2（26200.9974），WSL 3.0.5.0，客體 Ubuntu 24.04.5 LTS（x86_64），核心 `6.18.58.1-microsoft-standard-WSL2`。 |
| NVIDIA GPU passthrough | **PASS**。客體 `/dev/dxg` 存在。客體 `nvidia-smi` 列出 RTX 5060 Ti、16,311 MiB、Windows 驅動 621.24、CUDA UMD 13.5。`libcuda.so.1` 的 `cuInit` 及 `cuDeviceGetCount` 成功，回報 1 張卡，`cuDriverGetVersion` 為 13050。 |
| CUDA / PyTorch 需求 | **已盤點**。客體 Python 3.12.3、glibc 2.39，`venv` 可匯入，`ensurepip`、`pip`、`torch`、`nvcc` 均缺。CUDA 鏈路已驗證至驅動初始化與裝置列舉，PyTorch 張量運算待安裝 wheel 後驗證。 |
| 一般 Linux 使用者 | **BLOCKED**。客體診斷明確使用 `-u root`。無人值守階段嘗試讀取預設帳號，沙箱回報 `Wsl/E_ACCESSDENIED`（退出碼 -1）。因此預設帳號仍待確認，若需要首次帳號設定，留待一般 Windows 工作階段操作。 |

## 執行證據

- `wsl-20261203-001600-6054-{version,list,gpu}.*` 保存 Windows 基線。版本與 GPU 探測退出碼 0，清單退出碼 -1 並明示當時無已註冊發行版。
- `wsl-20261203-001633-8916-install.*` 保存安裝結果。`wsl-20261203-001743-6755-{installed,guest}.*` 保存版本與客體探測結果。三項均已完成、退出碼 0。
- `wsl-20261203-001824-2290-default-user.*` 保存無人值守階段的權限錯誤。初始沙箱發行版查詢也回報同一錯誤；前一階段已授權的宿主查詢及安裝成功。
- 每項均有 `.stdout.log`、`.stderr.log` 及 `.result.txt`；這些 `stderr` 檔案均為空，WSL 的權限訊息出現在 stdout。首次雜湊嘗試遇到工具宿主沒有 `Get-FileHash` 及靜態 `HashData` 方法，最後以串流 `SHA256.Create().ComputeHash()` 成功核對。

## 接續操作

在一般 Windows PowerShell 前景執行下列命令。若 Ubuntu 顯示首次設定提示，在此建立一般 Linux 使用者：

```powershell
wsl.exe -d Ubuntu-24.04
```

在 Ubuntu 以一般使用者執行下列命令。`sudo` 需要 Linux 套件管理權限，APT 與 wheel 安裝需要套件來源網路或本地套件鏡像。這些安裝留給接續階段。PyTorch 官方提供支援 Blackwell 的 Linux CUDA 12.8 wheel，下例是可重現的官方基線，實際研究版本依專案相依性選定。[PyTorch Blackwell 支援](https://pytorch.org/blog/pytorch-2-7/) · [PyTorch 安裝需求](https://pytorch.org/get-started/locally/)

```bash
id -un
sudo apt-get update && sudo apt-get install -y python3-venv
python3 -m venv "$HOME/.venvs/local-llm-lab"
source "$HOME/.venvs/local-llm-lab/bin/activate"
python -m pip install 'torch==2.7.0' --index-url https://download.pytorch.org/whl/cu128
python -c 'import torch; assert torch.cuda.is_available(); x=torch.tensor([1,2],device="cuda"); assert (x*x).sum().item()==5; print(torch.__version__,torch.version.cuda,torch.cuda.get_device_name(0),torch.cuda.get_device_capability(0))'
```

現有 Windows NVIDIA 驅動提供 WSL 的 `libcuda.so.1`。預編譯 PyTorch wheel 會帶入 CUDA runtime 相依套件。需要 `nvcc` 編譯 CUDA extension 時，才依 wheel 及 extension 需求安裝 NVIDIA 的 toolkit-only 套件。CUDA 13.5 是實測驅動 API 版本。[NVIDIA CUDA on WSL 指南](https://docs.nvidia.com/cuda/wsl-user-guide/)

若需要重跑驅動診斷，可在一般 Windows PowerShell 執行 `wsl.exe -d Ubuntu-24.04 --exec /usr/bin/python3 /mnt/d/Local-LLM-Lab/scripts/check-wsl-gpu.py`。

本次操作限於 WSL 與本研究工作區。OB-SF 無變更，訓練及大型權重下載均未啟動，沒有委派本地 LLM。
