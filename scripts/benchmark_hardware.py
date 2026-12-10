"""Observe local resources without changing Ollama server settings."""
import ctypes
import json
import os
import platform
import socket
import subprocess
from ctypes import wintypes
from pathlib import Path

import httpx

from app.llm import InferenceError
from scripts.benchmark_core import Config
from scripts.smoke_ollama import request_json


def schedule(rows: list[dict], cfg: Config, mode: str) -> list[tuple]:
    if mode != "hardware":
        return [("benchmark", model, row) for model in cfg.models for row in rows]
    if not cfg.keep_alive:
        raise ValueError("Set a positive keep_alive in a separate hardware configuration")
    plan = []
    for model in cfg.models:
        for phase in ("first_access","warm_repeat"):
            plan.extend((phase,model,row) for row in rows)
    plan.extend(("alternating",model,row) for row in rows for model in cfg.models)
    return plan


class MemoryStatus(ctypes.Structure):
    _fields_ = [("length",wintypes.DWORD),("load",wintypes.DWORD)] + [
        (name,ctypes.c_ulonglong) for name in
        ("total","available","page_total","page_available","virtual","virtual_available","extended")]


class ProcessMemory(ctypes.Structure):
    _fields_ = [("length",wintypes.DWORD),("faults",wintypes.DWORD)] + [
        (name,ctypes.c_size_t) for name in
        ("peak_working","working","peak_paged","paged","peak_nonpaged","nonpaged","pagefile","peak_pagefile")]


def observation(client: httpx.Client) -> dict:
    result = dict(system_available_bytes=None,runner_working_set_bytes=None,resident_tags=None)
    if os.name == "nt":
        memory, process = MemoryStatus(), ProcessMemory()
        memory.length = ctypes.sizeof(memory)
        process.length = ctypes.sizeof(process)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            result["system_available_bytes"] = memory.available
        handle = ctypes.windll.kernel32.GetCurrentProcess
        handle.restype = wintypes.HANDLE
        if ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(handle()),ctypes.byref(process),process.length):
            result["runner_working_set_bytes"] = process.working
    try:
        inventory = request_json(client,"GET","/api/ps").get("models")
        if isinstance(inventory,list) and all(isinstance(m,dict) and isinstance(m.get("name"),str) for m in inventory):
            result["resident_tags"] = [m["name"] for m in inventory]
    except InferenceError:
        pass
    return result


def command_output(args: list[str], directory: Path | None = None) -> str | None:
    try:
        result = subprocess.run(args, cwd=directory, capture_output=True, check=True,
                                encoding="utf-8", timeout=12)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    return result.stdout.strip() or None


def windows_inventory() -> dict:
    """Query firmware/OS inventories without serial numbers or unique device IDs."""
    query = """
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $system = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue
    $processors = @(Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue)
    $ram = @(Get-CimInstance Win32_PhysicalMemory -ErrorAction SilentlyContinue)
    $gpu = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue)
    [pscustomobject]@{
        manufacturer = $system.Manufacturer
        model = $system.Model
        cpu_models = @($processors | ForEach-Object { $_.Name })
        physical_cores = @($processors | ForEach-Object { $_.NumberOfCores })
        module_bytes = @($ram | ForEach-Object { $_.Capacity })
        gpu_names = @($gpu | ForEach-Object { $_.Name })
    } | ConvertTo-Json -Compress
    """
    raw = command_output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query])
    try:
        inventory = json.loads(raw or "{}")
    except ValueError:
        return {}
    return inventory if isinstance(inventory, dict) else {}


def hardware_snapshot(client: httpx.Client, root: Path) -> dict:
    data = windows_inventory() if os.name == "nt" else {}

    def names(field: str) -> list[str] | None:
        values = data.get(field)
        if isinstance(values, list):
            return [s.strip() for s in values if isinstance(s, str) and s.strip()] or None
        return None

    def total(field: str) -> int | None:
        values = data.get(field)
        if isinstance(values, list) and values and all(type(n) is int and n > 0 for n in values):
            return sum(values)
        return None

    return dict(platform=platform.platform() or None, os=platform.system() or None,
                os_version=platform.version() or None, host=socket.gethostname() or None,
                manufacturer=data.get("manufacturer") or None, model=data.get("model") or None,
                cpu=platform.processor() or None, cpu_models=names("cpu_models"),
                physical_cpu_cores=total("physical_cores"), logical_cpu_count=os.cpu_count(),
                installed_ram_bytes=total("module_bytes"), gpu_names=names("gpu_names"),
                python_version=platform.python_version(),
                git_commit=command_output(["git", "rev-parse", "--verify", "HEAD"], root),
                before_execution=observation(client))
