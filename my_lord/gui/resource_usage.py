"""Read Windows working set and system RAM; sample NVIDIA device memory off the UI thread."""
import ctypes
from ctypes import wintypes
import os
import shutil
import subprocess
import threading
import time


class MemoryStatus(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
        (name, ctypes.c_ulonglong) for name in
        ("total", "free", "page_total", "page_free", "virt_total", "virt_free", "extended")
    ]


class ProcessMemory(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in
        ("peak", "working_set", "paged_peak", "paged", "nonpaged_peak", "nonpaged", "page", "peak_page")
    ]


_gpu = ""
_next_gpu = 0.0
_nvidia = shutil.which("nvidia-smi")


def _sample_gpu():
    global _gpu
    try:
        result = subprocess.run([_nvidia, "--query-gpu=index,memory.used,memory.total",
                                 "--format=csv,noheader,nounits"], capture_output=True,
                                text=True, timeout=3, check=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        values = []
        for line in result.stdout.splitlines():
            index, used, total = map(int, line.split(","))
            values.append(f"GPU {index} VRAM  {used/1024:.1f}/{total/1024:.1f} GiB")
        _gpu = " · ".join(values)
    except (OSError, ValueError, subprocess.SubprocessError):
        _gpu = ""


def ram_summary():
    global _next_gpu
    parts = []
    if os.name == "nt":
        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            parts.append(f"System RAM  {(status.total-status.free)/2**30:.1f}/{status.total/2**30:.1f} GiB")
        memory = ProcessMemory()
        memory.length = ctypes.sizeof(memory)
        if ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(-1), ctypes.byref(memory), memory.length):
            parts.append(f"My Lord process RAM  {memory.working_set/2**20:.0f} MiB")
    if _nvidia and time.monotonic() >= _next_gpu:
        _next_gpu = time.monotonic() + 6
        threading.Thread(target=_sample_gpu, daemon=True).start()
    if _gpu:
        parts.append(_gpu)
    return " · ".join(parts)
