"""What this machine is: its memory, and which engine can run on it."""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from dataclasses import dataclass

GIB = 1024**3


@dataclass(frozen=True)
class Machine:
    ram_gb: int
    engine: str  # "mflux" on Apple Silicon, "diffusers" elsewhere


def ram_gb() -> int:
    if sys.platform == "darwin":
        size = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=True).stdout)
    elif sys.platform == "win32":
        size = _windows_memory()
    else:
        size = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return round(size / GIB)


def chip() -> str:
    """The processor's name on a Mac, such as 'Apple M1 Max'."""
    return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()


def _windows_memory() -> int:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in ("total", "avail", "page", "page_avail", "virt", "virt_avail", "ext")
        ]

    status = Status(length=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.total


def detect() -> Machine:
    apple = sys.platform == "darwin" and platform.machine() == "arm64"
    return Machine(ram_gb=ram_gb(), engine="mflux" if apple else "diffusers")
