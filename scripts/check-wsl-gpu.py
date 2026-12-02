import ctypes
import importlib.util
import os
import platform
import shutil
import subprocess
import sys


def check_cuda(status, operation):
    if status != 0:
        raise RuntimeError(f"{operation} failed with CUDA result {status}")


def main():
    print(f"OS={platform.freedesktop_os_release()['PRETTY_NAME']}", flush=True)
    print(f"kernel={platform.release()} arch={platform.machine()} uid={os.getuid()}", flush=True)
    print(f"python={sys.version.split()[0]} libc={platform.libc_ver()}", flush=True)
    for module in ("venv", "ensurepip", "pip", "torch"):
        print(f"{module}={importlib.util.find_spec(module) is not None}", flush=True)
    print(f"nvcc={shutil.which('nvcc')}", flush=True)
    print(f"dxg={os.path.exists('/dev/dxg')}", flush=True)
    subprocess.run(["/usr/lib/wsl/lib/nvidia-smi"], check=True)

    cuda = ctypes.CDLL("/usr/lib/wsl/lib/libcuda.so.1")
    check_cuda(cuda.cuInit(0), "cuInit")
    count = ctypes.c_int()
    check_cuda(cuda.cuDeviceGetCount(ctypes.byref(count)), "cuDeviceGetCount")
    if count.value == 0:
        raise RuntimeError("CUDA reported zero devices")
    version = ctypes.c_int()
    check_cuda(cuda.cuDriverGetVersion(ctypes.byref(version)), "cuDriverGetVersion")
    print(f"cuda_driver_api={version.value} cuda_devices={count.value}")


if __name__ == "__main__":
    main()
