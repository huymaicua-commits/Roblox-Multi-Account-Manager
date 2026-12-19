"""Multi-Instance Mutex engine & Roblox process/window management on Windows.

Holds Windows kernel mutex handles for `ROBLOX_singletonEvent` and
`ROBLOX_singletonMutex` so multiple RobloxPlayerBeta.exe processes can run
concurrently without closing each other.
"""

from __future__ import annotations

import ctypes
import math
import os
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import psutil

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)

_ERROR_INVALID_HANDLE = 6
_ERROR_ALREADY_EXISTS = 183

_SW_RESTORE = 9
_SPI_GETWORKAREA = 0x0030
_SWP_NOZORDER = 0x0004
_SWP_SHOWWINDOW = 0x0040

_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE

_kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
_kernel32.ReleaseMutex.restype = wintypes.BOOL

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL

_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


_user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
_user32.SetWindowTextW.restype = wintypes.BOOL
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.ShowWindow.restype = wintypes.BOOL
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
_user32.SetWindowPos.restype = wintypes.BOOL
_user32.SystemParametersInfoW.argtypes = [
    wintypes.UINT,
    wintypes.UINT,
    wintypes.LPVOID,
    wintypes.UINT,
]
_user32.SystemParametersInfoW.restype = wintypes.BOOL


@dataclass
class RobloxProcessInfo:
    pid: int
    name: str
    memory_mb: float
    cpu_percent: float
    uptime_seconds: float
    hwnd: int | None = None
    window_title: str = ""
    account_name: str = ""


class MultiInstanceManager:
    """Manages Roblox singleton mutexes and tracks active Roblox Player windows."""

    SINGLETON_NAMES = ("ROBLOX_singletonEvent", "ROBLOX_singletonMutex")
    ROBLOX_PROCESS_NAMES = {"robloxplayerbeta.exe", "robloxplayerlauncher.exe"}

    def __init__(self) -> None:
        self._handles: dict[str, int] = {}
        self.enabled: bool = False
        self.status_code: str = "off"  # "active", "conflict", "off", "error"
        self.status_message: str = "Chế độ Multi-Instance đang tắt."
        self.pid_account_map: dict[int, str] = {}

    @staticmethod
    def cleanup_hidden_tray_processes() -> int:
        """Terminates hidden `RobloxPlayerBeta.exe --launch-to-tray` zombies (never touches visible games)."""
        killed = 0
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if (proc.info.get("name") or "").lower() != "robloxplayerbeta.exe":
                    continue
                cmdline = proc.info.get("cmdline") or []
                if any("--launch-to-tray" in str(arg).lower() for arg in cmdline):
                    proc.terminate()
                    killed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if killed:
            time.sleep(0.5)
        return killed

    @staticmethod
    def configure_external_roblox_shortcuts(enable_multi_arg: bool = True) -> tuple[int, str]:
        """Adds or removes `--app` on Desktop/Start Menu `Roblox Player.lnk` shortcuts.

        Roblox's 2025/2026 `NoReload Detector` exits a 2nd direct launch when arguments are empty;
        passing `--app` bypasses NoReload cleanly so double-clicking Roblox Player outside the
        manager opens multiple independent tabs whenever Multi-Instance is active.
        """
        arg_val = "--app" if enable_multi_arg else ""
        ps_script = (
            "$ws = New-Object -ComObject WScript.Shell; "
            "$count = 0; "
            "$dirs = @(\"$env:USERPROFILE\\Desktop\", \"$env:USERPROFILE\\OneDrive\\Desktop\", "
            "\"$env:APPDATA\\Microsoft\\Windows\\Start Menu\\Programs\\Roblox\"); "
            "foreach ($d in $dirs) { "
            "  if (Test-Path $d) { "
            "    Get-ChildItem $d -Filter 'Roblox Player*.lnk' -ErrorAction SilentlyContinue | ForEach-Object { "
            "      try { "
            "        $sc = $ws.CreateShortcut($_.FullName); "
            f"        $sc.Arguments = '{arg_val}'; "
            "        $sc.Save(); "
            "        $count++; "
            "      } catch {} "
            "    } "
            "  } "
            "} "
            "Write-Output $count"
        )
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            cnt = int((res.stdout or "0").strip().splitlines()[-1]) if (res.stdout or "").strip() else 0
            if enable_multi_arg:
                return cnt, f"Đã cấu hình {cnt} lối tắt Roblox Player (--app) để mở nhiều tab từ bên ngoài."
            return cnt, f"Đã khôi phục {cnt} lối tắt Roblox Player về mặc định."
        except Exception as exc:
            return 0, f"Không cập nhật được lối tắt Roblox Player: {exc}"

    def enable(self) -> tuple[bool, str]:
        """Acquires the Roblox singleton mutexes before Roblox starts."""
        self.disable()
        # Clean hidden --launch-to-tray zombies that silently hold ROBLOX_singletonEvent
        self.cleanup_hidden_tray_processes()
        conflicts: list[str] = []
        acquired: list[str] = []

        for name in self.SINGLETON_NAMES:
            ctypes.set_last_error(0)
            handle = _kernel32.CreateMutexW(None, True, name)
            err = ctypes.get_last_error()

            if not handle:
                if err == _ERROR_INVALID_HANDLE:
                    conflicts.append(name)
                else:
                    conflicts.append(f"{name} (err={err})")
                continue

            if err == _ERROR_ALREADY_EXISTS:
                # Another process already holds this kernel object
                _kernel32.CloseHandle(handle)
                conflicts.append(name)
                continue

            self._handles[name] = int(handle)
            acquired.append(name)

        if conflicts:
            self.enabled = bool(self._handles)
            self.status_code = "conflict"
            self.status_message = (
                "Phát hiện Roblox hoặc phần mềm Multi-Roblox khác đang chạy trước! "
                "Hãy bấm 'Đóng tất cả Roblox & Kích hoạt lại' để bật Multi-Instance hoàn toàn."
            )
            return False, self.status_message

        self.enabled = True
        self.status_code = "active"
        self.status_message = "Multi-Instance ĐANG BẬT — Bạn có thể mở nhiều tài khoản Roblox cùng lúc."
        return True, self.status_message

    def disable(self) -> None:
        """Releases held mutex handles."""
        for handle in list(self._handles.values()):
            try:
                _kernel32.ReleaseMutex(handle)
            except Exception:
                pass
            try:
                _kernel32.CloseHandle(handle)
            except Exception:
                pass
        self._handles.clear()
        self.enabled = False
        self.status_code = "off"
        self.status_message = "Chế độ Multi-Instance đang tắt."

    def register_launched_pid(self, pid: int, account_name: str) -> None:
        if pid > 0 and account_name:
            self.pid_account_map[pid] = account_name

    def list_roblox_processes(self) -> list[RobloxProcessInfo]:
        """Returns all active RobloxPlayerBeta.exe processes with window & memory info."""
        windows_by_pid = self._get_visible_windows_by_pid()
        results: list[RobloxProcessInfo] = []
        now = time.time()
        alive_pids: set[int] = set()

        for proc in psutil.process_iter(["pid", "name", "memory_info", "create_time", "cmdline"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                if pname != "robloxplayerbeta.exe":
                    continue
                cmdline = proc.info.get("cmdline") or []
                if any("--launch-to-tray" in str(arg).lower() for arg in cmdline):
                    continue
                pid = int(proc.info["pid"])
                alive_pids.add(pid)
                mem_info = proc.info.get("memory_info")
                mem_mb = round((mem_info.rss / (1024 * 1024)), 1) if mem_info else 0.0
                create_t = float(proc.info.get("create_time") or now)
                uptime = max(0.0, now - create_t)
                hwnd, title = windows_by_pid.get(pid, (None, ""))
                account_name = self.pid_account_map.get(pid, "")
                results.append(
                    RobloxProcessInfo(
                        pid=pid,
                        name=proc.info.get("name") or "RobloxPlayerBeta.exe",
                        memory_mb=mem_mb,
                        cpu_percent=0.0,
                        uptime_seconds=uptime,
                        hwnd=hwnd,
                        window_title=title,
                        account_name=account_name,
                    )
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # Clean dead PIDs from mapping
        for stale in list(self.pid_account_map.keys()):
            if stale not in alive_pids:
                self.pid_account_map.pop(stale, None)

        results.sort(key=lambda x: x.uptime_seconds, reverse=True)
        return results

    def kill_process(self, pid: int) -> bool:
        try:
            proc = psutil.Process(pid)
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except psutil.TimeoutExpired:
                proc.kill()
            self.pid_account_map.pop(pid, None)
            return True
        except Exception:
            return False

    def kill_all_roblox(self) -> int:
        """Terminates all running Roblox Player processes. Returns count killed."""
        killed = 0
        targets: list[psutil.Process] = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                if pname in self.ROBLOX_PROCESS_NAMES:
                    targets.append(proc)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        for proc in targets:
            try:
                proc.terminate()
                killed += 1
            except Exception:
                pass

        _, alive = psutil.wait_procs(targets, timeout=2.5)
        for proc in alive:
            try:
                proc.kill()
            except Exception:
                pass

        self.pid_account_map.clear()
        return killed

    def focus_window(self, hwnd: int | None) -> bool:
        if not hwnd:
            return False
        try:
            _user32.ShowWindow(hwnd, _SW_RESTORE)
            _user32.SetForegroundWindow(hwnd)
            return True
        except Exception:
            return False

    def rename_process_window(self, pid: int, new_title: str) -> bool:
        windows = self._get_visible_windows_by_pid()
        hwnd_title = windows.get(pid)
        if not hwnd_title or not hwnd_title[0]:
            return False
        try:
            return bool(_user32.SetWindowTextW(hwnd_title[0], new_title))
        except Exception:
            return False

    def tile_roblox_windows(self) -> int:
        """Arranges all visible Roblox Player windows neatly in a grid across the screen."""
        procs = [p for p in self.list_roblox_processes() if p.hwnd]
        count = len(procs)
        if count == 0:
            return 0

        rect = _RECT()
        ok = _user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        if not ok:
            left, top, width, height = 0, 0, 1920, 1040
        else:
            left, top = rect.left, rect.top
            width = rect.right - rect.left
            height = rect.bottom - rect.top

        cols = math.ceil(math.sqrt(count))
        rows = math.ceil(count / cols)
        cell_w = max(320, width // cols)
        cell_h = max(240, height // rows)

        arranged = 0
        for idx, info in enumerate(procs):
            if not info.hwnd:
                continue
            r = idx // cols
            c = idx % cols
            x = left + c * cell_w
            y = top + r * cell_h
            try:
                _user32.ShowWindow(info.hwnd, _SW_RESTORE)
                _user32.SetWindowPos(
                    info.hwnd,
                    None,
                    x,
                    y,
                    cell_w,
                    cell_h,
                    _SWP_NOZORDER | _SWP_SHOWWINDOW,
                )
                arranged += 1
            except Exception:
                continue
        return arranged

    @staticmethod
    def _get_visible_windows_by_pid() -> dict[int, tuple[int, str]]:
        mapping: dict[int, tuple[int, str]] = {}

        def _callback(hwnd: int, _lparam: int) -> bool:
            if not _user32.IsWindowVisible(hwnd):
                return True
            length = _user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            _user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True

            pid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pid_val = int(pid.value)
            # Prefer windows whose title mentions Roblox
            if pid_val not in mapping or "roblox" in title.lower():
                mapping[pid_val] = (hwnd, title)
            return True

        cb = _WNDENUMPROC(_callback)
        _user32.EnumWindows(cb, 0)
        return mapping
