"""Observe local resources without changing Ollama server settings."""
import ctypes
import os
from ctypes import wintypes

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
