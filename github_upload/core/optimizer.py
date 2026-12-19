"""Safe Windows performance optimizer & official Roblox ClientSettings preset for multi-account AFK.

Uses ONLY standard Windows APIs (SetProcessWorkingSetSize / process priority / SetWindowPos)
and Roblox's built-in ClientSettings/ClientAppSettings.json configuration — zero memory
injection or client tampering.
"""

from __future__ import annotations

import ctypes
import json
import math
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

import psutil

from core.multi_instance import MultiInstanceManager

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_QUERY_INFORMATION = 0x0400

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.SetProcessWorkingSetSize.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
_kernel32.SetProcessWorkingSetSize.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD


@dataclass
class OptimizationResult:
    processes_affected: int
    ram_before_mb: float
    ram_after_mb: float
    message: str


class PerformanceOptimizer:
    """Reduces CPU, GPU, and RAM load when running multiple Roblox instances safely."""

    def __init__(self, multi_mgr: MultiInstanceManager) -> None:
        self.multi_mgr = multi_mgr
        self._last_pid_trim: dict[int, float] = {}

    @staticmethod
    def _get_foreground_pid() -> int:
        try:
            hwnd = _user32.GetForegroundWindow()
            if not hwnd:
                return -1
            pid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return int(pid.value)
        except Exception:
            return -1

    @staticmethod
    def get_system_ram_info() -> tuple[float, float, float]:
        """Returns (used_gb, total_gb, percent)."""
        vm = psutil.virtual_memory()
        return (
            round(vm.used / (1024 ** 3), 2),
            round(vm.total / (1024 ** 3), 2),
            round(vm.percent, 1),
        )

    def trim_roblox_ram(
        self,
        min_uptime_sec: float = 0.0,
        min_proc_mb: float = 0.0,
        only_if_sys_ram_pct: float = 0.0,
        max_procs_per_tick: int = 0,
        per_pid_cooldown_sec: float = 0.0,
        skip_foreground: bool = False,
    ) -> OptimizationResult:
        """Gently trims unused working-set RAM without causing page-fault Not Responding freezes.

        In continuous mode, trims at most 1 background window per cycle with a long per-PID
        cooldown and skips the active foreground window so disk thrashing never happens.
        """
        import time as _time

        procs = self.multi_mgr.list_roblox_processes()
        if not procs:
            return OptimizationResult(0, 0.0, 0.0, "Không có cửa sổ Roblox nào đang chạy.")

        _, _, sys_pct = self.get_system_ram_info()
        if only_if_sys_ram_pct > 0 and sys_pct < only_if_sys_ram_pct:
            total_now = round(sum(p.memory_mb for p in procs), 1)
            return OptimizationResult(0, total_now, total_now, "RAM hệ thống đang ổn định.")

        now = _time.time()
        fg_pid = self._get_foreground_pid() if skip_foreground else -1

        targets = [
            p
            for p in procs
            if p.uptime_seconds >= min_uptime_sec
            and p.memory_mb >= min_proc_mb
            and p.pid != fg_pid
            and (now - self._last_pid_trim.get(p.pid, 0.0)) >= per_pid_cooldown_sec
        ]
        if not targets:
            total_now = round(sum(p.memory_mb for p in procs), 1)
            return OptimizationResult(0, total_now, total_now, "RAM các cửa sổ Roblox hiện đang ở mức ổn định.")

        # Trim heaviest background window(s) first, capped to avoid simultaneous I/O spikes
        targets.sort(key=lambda x: -x.memory_mb)
        if max_procs_per_tick > 0:
            targets = targets[:max_procs_per_tick]

        ram_before = sum(p.memory_mb for p in targets)
        trimmed = 0
        max_size_t = ctypes.c_size_t(-1).value

        for p in targets:
            handle = _kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_QUERY_INFORMATION, False, p.pid)
            if handle:
                try:
                    if _kernel32.SetProcessWorkingSetSize(handle, max_size_t, max_size_t):
                        trimmed += 1
                        self._last_pid_trim[p.pid] = now
                finally:
                    _kernel32.CloseHandle(handle)

        target_pids = {p.pid for p in targets}
        procs_after = [p for p in self.multi_mgr.list_roblox_processes() if p.pid in target_pids]
        ram_after = sum(p.memory_mb for p in procs_after)
        saved = max(0.0, ram_before - ram_after)
        return OptimizationResult(
            processes_affected=trimmed,
            ram_before_mb=round(ram_before, 1),
            ram_after_mb=round(ram_after, 1),
            message=(
                f"Đã tối ưu RAM nhẹ cho {trimmed} cửa sổ Roblox: "
                f"{ram_before:,.0f} MB → {ram_after:,.0f} MB (giảm {saved:,.0f} MB)."
            ),
        )

    def set_roblox_low_priority(self, idle: bool = False, min_uptime_sec: float = 0.0) -> int:
        """Lowers CPU scheduling priority of Roblox processes so Windows stays responsive."""
        target_prio = psutil.IDLE_PRIORITY_CLASS if idle else psutil.BELOW_NORMAL_PRIORITY_CLASS
        changed = 0
        for p in self.multi_mgr.list_roblox_processes():
            if p.uptime_seconds < min_uptime_sec:
                continue
            try:
                proc = psutil.Process(p.pid)
                if proc.nice() != target_prio:
                    proc.nice(target_prio)
                    changed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return changed

    def shrink_all_roblox_windows(self, width: int = 340, height: int = 230) -> int:
        """Shrinks all visible Roblox windows into compact mini-grid tiles to cut GPU pixel fill load."""
        procs = [p for p in self.multi_mgr.list_roblox_processes() if p.hwnd]
        if not procs:
            return 0

        from core.multi_instance import _RECT, _SPI_GETWORKAREA, _SW_RESTORE, _SWP_NOZORDER, _SWP_SHOWWINDOW, _user32

        rect = _RECT()
        ok = _user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        if not ok:
            left, top, scr_w = 0, 0, 1920
        else:
            left, top = rect.left, rect.top
            scr_w = max(width, rect.right - rect.left)

        cols = max(1, scr_w // width)
        arranged = 0
        for idx, info in enumerate(procs):
            if not info.hwnd:
                continue
            r = idx // cols
            c = idx % cols
            x = left + c * width
            y = top + r * height
            try:
                _user32.ShowWindow(info.hwnd, _SW_RESTORE)
                _user32.SetWindowPos(
                    info.hwnd,
                    None,
                    x,
                    y,
                    width,
                    height,
                    _SWP_NOZORDER | _SWP_SHOWWINDOW,
                )
                arranged += 1
            except Exception:
                continue
        return arranged

    # --- Official Roblox ClientSettings/ClientAppSettings.json Low-Spec Preset ---

    @staticmethod
    def _client_settings_file(roblox_exe: Path) -> Path:
        return roblox_exe.parent / "ClientSettings" / "ClientAppSettings.json"

    @classmethod
    def is_low_spec_enabled(cls, roblox_exe: Path | None) -> tuple[bool, int | None]:
        if not roblox_exe or not roblox_exe.is_file():
            return False, None
        cfg = cls._client_settings_file(roblox_exe)
        if not cfg.is_file():
            return False, None
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            fps = data.get("DFIntTaskSchedulerTargetFps")
            return True, int(fps) if isinstance(fps, (int, float)) else None
        except Exception:
            return False, None

    @classmethod
    def apply_low_spec_graphics(cls, roblox_exe: Path | None, target_fps: int = 15) -> tuple[bool, str]:
        """Writes an ultra-light ClientAppSettings.json (low FPS cap, shadows/postFX off, low textures)."""
        if not roblox_exe or not roblox_exe.is_file():
            return False, "Không tìm thấy RobloxPlayerBeta.exe để áp dụng cấu hình."

        cfg = cls._client_settings_file(roblox_exe)
        cfg.parent.mkdir(parents=True, exist_ok=True)
        fps_clamped = max(5, min(60, int(target_fps)))

        payload = {
            "DFIntTaskSchedulerTargetFps": fps_clamped,
            "FFlagDisablePostFx": True,
            "FIntRenderShadowIntensity": 0,
            "DFFlagTextureQualityOverrideEnabled": True,
            "DFIntTextureQualityOverride": 0,
            "DFFlagDisableDPIScale": True,
            "FIntTerrainArraySliceSize": 4,
            "FFlagGlobalWindRendering": False,
        }
        try:
            cfg.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            return (
                True,
                f"Đã bật Chế độ Siêu Nhẹ ({fps_clamped} FPS, tắt bóng & hiệu ứng, texture thấp). "
                "Các cửa sổ Roblox mở mới từ bây giờ sẽ nhẹ CPU/GPU hơn rất nhiều!",
            )
        except OSError as exc:
            return False, f"Không thể ghi cấu hình đồ họa: {exc}"

    @classmethod
    def restore_default_graphics(cls, roblox_exe: Path | None) -> tuple[bool, str]:
        """Removes ClientAppSettings.json to restore Roblox's default graphics & 60 FPS."""
        if not roblox_exe or not roblox_exe.is_file():
            return False, "Không tìm thấy RobloxPlayerBeta.exe."
        cfg = cls._client_settings_file(roblox_exe)
        try:
            if cfg.is_file():
                cfg.unlink()
            return True, "Đã khôi phục đồ họa Roblox về mặc định (60 FPS)."
        except OSError as exc:
            return False, f"Không thể xóa file cấu hình: {exc}"
