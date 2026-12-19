"""Resource checks for the approved overnight audio work."""
import ctypes
from ctypes import wintypes
import subprocess
import time
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parent.parent / "logs/train-audio"
class MemoryStatus(ctypes.Structure):
    _fields_ = [("length",wintypes.DWORD),("load",wintypes.DWORD)] + [
        (name,ctypes.c_ulonglong) for name in
        ("total_phys","available_phys","total_page","available_page","total_virtual","available_virtual","extended")]
def free_ram_mb():
    status=MemoryStatus()
    status.length=ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("Cannot check system memory")
    return status.available_phys/1048576
def configure():
    import torch
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    kernel=ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype=wintypes.HANDLE
    kernel.SetPriorityClass.argtypes=(wintypes.HANDLE,wintypes.DWORD)
    kernel.SetPriorityClass.restype=wintypes.BOOL
    if not kernel.SetPriorityClass(kernel.GetCurrentProcess(),0x4000):
        raise OSError("Cannot lower process priority")
def wait_for_room():
    started=time.monotonic()
    announced=False
    while True:
        try:
            result=subprocess.run(["nvidia-smi","--query-gpu=memory.free","--format=csv,noheader,nounits"],
                                  capture_output=True,text=True,timeout=10,check=True)
            free_gpu=int(result.stdout.strip().splitlines()[0])
            free_ram=free_ram_mb()
        except (OSError,ValueError,subprocess.SubprocessError):
            free_gpu,free_ram=0,0
        if free_gpu>=3500 and free_ram>=4096 and not (ROOT/"PAUSE").exists():
            return
        if not announced:
            print(f"Waiting: GPU {free_gpu} MB free; RAM {free_ram:.0f} MB free.",flush=True)
            announced=True
        if "torch" in sys.modules:
            sys.modules["torch"].cuda.empty_cache()
        if time.monotonic()-started>1800:
            raise SystemExit("Stopped after 30 minutes waiting for resources. Checkpoint retained.")
        time.sleep(15)
