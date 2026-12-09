from __future__ import annotations

import ctypes
import platform
import shutil
from pathlib import Path

from django.conf import settings

from .base import BaseTool, ToolResult


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


class SystemHealthTool(BaseTool):
    name = "system_health"

    def run(self, query: str) -> ToolResult:
        metrics: dict = {
            "platform": f"{platform.system()} {platform.release()}",
            "machine": platform.machine(),
        }

        try:
            mem = _MemoryStatusEx()
            mem.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                total_gb = round(mem.ullTotalPhys / (1024 ** 3), 2)
                avail_gb = round(mem.ullAvailPhys / (1024 ** 3), 2)
                used_gb = round(total_gb - avail_gb, 2)
                metrics["ram_total_gb"] = total_gb
                metrics["ram_used_gb"] = used_gb
                metrics["ram_percent"] = int(mem.dwMemoryLoad)
        except Exception:
            pass

        try:
            power = _SystemPowerStatus()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power)):
                pct = int(power.BatteryLifePercent)
                metrics["battery_percent"] = pct if 0 <= pct <= 100 else None
                metrics["ac_plugged_in"] = power.ACLineStatus == 1
        except Exception:
            pass

        try:
            root = Path(settings.REPO_ROOT).anchor or "C:\\"
            usage = shutil.disk_usage(root)
            metrics["disk_drive"] = root
            metrics["disk_total_gb"] = round(usage.total / (1024 ** 3), 1)
            metrics["disk_free_gb"] = round(usage.free / (1024 ** 3), 1)
            metrics["disk_used_percent"] = round(((usage.total - usage.free) / max(usage.total, 1)) * 100, 1)
        except Exception:
            pass

        try:
            uptime_ms = ctypes.windll.kernel32.GetTickCount64()
            uptime_hours = round(uptime_ms / 3_600_000, 1)
            metrics["uptime_hours"] = uptime_hours
        except Exception:
            pass

        return ToolResult(
            name=self.name,
            success=True,
            summary="Collected live system hardware and battery telemetry.",
            data=[metrics],
        )
