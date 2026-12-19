"""Automatic Launch Watchdog & Self-Healing Diagnostics for Roblox Multi-Account Manager.

Watches each newly launched RobloxPlayerBeta.exe process. If the game window fails to
appear, crashes early, or hits a known error (Error 403, stale cookies, hung process,
corrupted flag cache, FastFlag crash, DNS/network timeout), diagnoses the root cause
from the latest Roblox log, applies the targeted fix automatically, and retries launch.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import psutil

from core.launcher import RobloxLauncher
from core.multi_instance import MultiInstanceManager
from core.optimizer import PerformanceOptimizer
from core.roblox_api import RobloxAPI, RobloxAPIError
from core.storage import Account


@dataclass
class DiagnosisResult:
    code: str
    reason_vi: str
    fix_applied_vi: str
    should_retry: bool
    fallback_default_temp: bool = False


class LaunchAutoHealer:
    """Monitors a launched Roblox PID, diagnoses startup failures, and auto-repairs."""

    def __init__(
        self,
        api: RobloxAPI,
        multi_mgr: MultiInstanceManager,
        launcher: RobloxLauncher,
    ) -> None:
        self.api = api
        self.multi_mgr = multi_mgr
        self.launcher = launcher

    @staticmethod
    def _latest_player_log_after(since_ts: float) -> Path | None:
        local_app = os.environ.get("LOCALAPPDATA")
        if not local_app:
            return None
        logs_dir = Path(local_app) / "Roblox" / "logs"
        if not logs_dir.is_dir():
            return None
        candidates = []
        for f in logs_dir.glob("*_Player_*_last.log"):
            if "CrashHandler" in f.name:
                continue
            try:
                mtime = f.stat().st_mtime
                if mtime >= since_ts - 2.0:
                    candidates.append((mtime, f))
            except OSError:
                continue
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    @staticmethod
    def _read_log_tail(log_path: Path | None, max_chars: int = 24000) -> str:
        if not log_path or not log_path.is_file():
            return ""
        try:
            text = log_path.read_text(encoding="utf-8", errors="ignore")
            return text[-max_chars:]
        except OSError:
            return ""

    @staticmethod
    def _clear_flag_and_http_cache() -> None:
        local_app = os.environ.get("LOCALAPPDATA")
        if not local_app:
            return
        targets = [
            Path(local_app) / "Temp" / "Roblox" / "cache",
            Path(local_app) / "Roblox" / "LocalStorage" / "RobloxCookies.dat",
        ]
        for t in targets:
            try:
                if t.is_file():
                    t.unlink()
                elif t.is_dir():
                    for f in t.iterdir():
                        try:
                            if f.is_file():
                                f.unlink()
                        except OSError:
                            pass
            except OSError:
                pass

    @staticmethod
    def _ensure_standard_roblox_dirs() -> None:
        local_app = os.environ.get("LOCALAPPDATA")
        if not local_app:
            return
        for p in (
            Path(local_app) / "Roblox" / "logs",
            Path(local_app) / "Roblox" / "Downloads",
            Path(local_app) / "Temp" / "Roblox",
        ):
            try:
                if os.path.isjunction(p):
                    subprocess.run(
                        ["cmd", "/c", "rmdir", str(p)],
                        capture_output=True,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                p.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass

    @staticmethod
    def _flush_dns() -> None:
        try:
            subprocess.run(
                ["ipconfig", "/flushdns"],
                capture_output=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    def _has_error_dialog_for_pid(self, pid: int) -> tuple[bool, str]:
        """Checks if the Roblox PID's visible window is an Error popup instead of the game."""
        windows = self.multi_mgr._get_visible_windows_by_pid()
        hw = windows.get(pid)
        if not hw:
            return False, ""
        title = hw[1]
        return True, title

    def wait_and_verify_startup(
        self,
        pid: int,
        started_at: float,
        timeout_seconds: float = 18.0,
    ) -> tuple[bool, str]:
        """Waits for Roblox PID to open a real game window & pass web login.

        Returns (ok, fail_hint).
        """
        deadline = time.time() + timeout_seconds
        window_seen_at: float | None = None

        while time.time() < deadline:
            time.sleep(1.5)
            # Check if process died early
            if not psutil.pid_exists(pid):
                return False, "process_exited"

            log_path = self._latest_player_log_after(started_at)
            log_text = self._read_log_tail(log_path)

            # Fast detection of 403 WebLogin error even while error popup is still open!
            if "WebLogin HTTP error, statusCode: 403" in log_text or (
                "authentication-ticket/redeem" in log_text and "status:403" in log_text
            ):
                return False, "error_403"

            if "RBXCRASH:" in log_text:
                return False, "rbx_crash"

            # Success signals in log: joined game server OR received web login response
            if (
                "Connection accepted from" in log_text
                or "Report game_join_loadtime" in log_text
                or "Received web login response" in log_text
            ):
                has_win, _ = self._has_error_dialog_for_pid(pid)
                if has_win:
                    return True, "ok"

            has_win, _ = self._has_error_dialog_for_pid(pid)
            if has_win and window_seen_at is None:
                window_seen_at = time.time()

            # If visible window stayed alive for 6+ seconds without 403/timeout error -> healthy!
            if window_seen_at and (time.time() - window_seen_at >= 6.0):
                if "HttpError: Timedout" in log_text and "users/authenticated/app-launch-info" in log_text:
                    return False, "network_timeout"
                return True, "ok"

        # Timed out waiting for window to appear
        if not psutil.pid_exists(pid):
            return False, "process_exited"
        has_win, _ = self._has_error_dialog_for_pid(pid)
        if has_win:
            return True, "ok"
        return False, "no_window_timeout"

    def diagnose_and_repair(
        self,
        account: Account,
        pid: int | None,
        fail_hint: str,
        started_at: float,
        custom_roblox_path: str = "",
        attempt: int = 1,
    ) -> DiagnosisResult:
        """Inspects Roblox logs & system state, applies a targeted fix, and returns diagnosis."""
        # Kill the broken/hung PID first so files aren't locked
        if pid and psutil.pid_exists(pid):
            self.multi_mgr.kill_process(pid)
            time.sleep(0.6)

        log_path = self._latest_player_log_after(started_at)
        log_text = self._read_log_tail(log_path)

        # 1. Check if cookie itself actually expired (401)
        try:
            self.api.validate_cookie(account.cookie)
        except RobloxAPIError as exc:
            if "401" in str(exc) or "hết hạn" in str(exc).lower():
                account.valid = False
                return DiagnosisResult(
                    code="cookie_expired",
                    reason_vi="Cookie của tài khoản đã hết hạn (401) — có thể do vừa đổi IP/VPN.",
                    fix_applied_vi="Cần đăng nhập lại tài khoản bằng nút '⚡ Mã 6 số' hoặc cập nhật Cookie mới.",
                    should_retry=False,
                )

        # 2. Error 403 authentication-ticket/redeem conflict
        if (
            fail_hint == "error_403"
            or "WebLogin HTTP error, statusCode: 403" in log_text
            or ("authentication-ticket/redeem" in log_text and "status:403" in log_text)
        ):
            self.launcher.prepare_clean_auth_state()
            self._clear_flag_and_http_cache()
            time.sleep(1.5)
            return DiagnosisResult(
                code="error_403",
                reason_vi="Xung đột xác thực Error 403 (cookie đệm RobloxCookies.dat hoặc tiến trình ẩn cũ).",
                fix_applied_vi="Đã đóng tiến trình ẩn --launch-to-tray, xóa sạch RobloxCookies.dat & cache cờ, xin Auth Ticket mới.",
                should_retry=True,
            )

        # 3. Roblox crash / ClientAppSettings FastFlags issue
        if fail_hint == "rbx_crash" or "RBXCRASH:" in log_text:
            exe = self.launcher.find_roblox_executable(custom_roblox_path)
            PerformanceOptimizer.restore_default_graphics(exe)
            self._clear_flag_and_http_cache()
            self._ensure_standard_roblox_dirs()
            return DiagnosisResult(
                code="rbx_crash",
                reason_vi="Roblox bị crash khi khởi động (RBXCRASH / xung đột cấu hình đồ họa hoặc cache cờ).",
                fix_applied_vi="Đã đặt lại đồ họa gốc (xóa ClientAppSettings.json) và xóa cache cờ bị lỗi.",
                should_retry=True,
                fallback_default_temp=True,
            )

        # 4. Network / DNS timeout
        if (
            fail_hint == "network_timeout"
            or ("HttpError: Timedout" in log_text and "Connection accepted" not in log_text)
        ):
            self._flush_dns()
            self.launcher.prepare_clean_auth_state()
            time.sleep(2.5)
            return DiagnosisResult(
                code="network_timeout",
                reason_vi="Kết nối tới máy chủ Roblox bị quá thời gian chờ (Timeout / rớt gói mạng).",
                fix_applied_vi="Đã làm mới bộ nhớ đệm DNS (ipconfig /flushdns) và dọn phiên cũ trước khi thử lại.",
                should_retry=True,
            )

        # 5. Missing/corrupted Roblox folders or TEMP path issue
        if "cannot find the path specified" in log_text.lower() or not log_path:
            self._ensure_standard_roblox_dirs()
            self.launcher.prepare_clean_auth_state()
            self._clear_flag_and_http_cache()
            return DiagnosisResult(
                code="path_or_env",
                reason_vi="Roblox không tạo được file khởi chạy hoặc thư mục tạm bị lỗi.",
                fix_applied_vi="Đã khôi phục thư mục chuẩn trên ổ C, dọn RobloxCookies.dat và chuyển về TEMP mặc định khi thử lại.",
                should_retry=True,
                fallback_default_temp=True,
            )

        # 6. Generic hung / no-window startup failure (escalating repair)
        self.launcher.prepare_clean_auth_state()
        self._clear_flag_and_http_cache()
        self._ensure_standard_roblox_dirs()
        fallback_temp = attempt >= 2
        if attempt >= 2:
            exe = self.launcher.find_roblox_executable(custom_roblox_path)
            PerformanceOptimizer.restore_default_graphics(exe)
            self._flush_dns()
            fix_msg = "Đã đóng tiến trình treo, xóa cache cờ/cookie, đặt lại đồ họa gốc, làm mới DNS và dùng TEMP mặc định."
        else:
            fix_msg = "Đã đóng tiến trình treo ngầm, dọn tiến trình --launch-to-tray và xóa RobloxCookies.dat + flag cache."

        return DiagnosisResult(
            code="hung_or_early_exit",
            reason_vi="Cửa sổ Roblox không hiện lên hoặc tự tắt sớm khi mới khởi chạy.",
            fix_applied_vi=fix_msg,
            should_retry=True,
            fallback_default_temp=fallback_temp,
        )

    def launch_with_self_heal(
        self,
        account: Account,
        place_id: str = "",
        job_id: str = "",
        private_code: str = "",
        launch_home_only: bool = False,
        custom_roblox_path: str = "",
        rename_window_title: bool = True,
        temp_dir: Path | None = None,
        max_attempts: int = 3,
        on_log: Callable[[str], None] | None = None,
    ) -> tuple[bool, int | None, str]:
        """Launches account, watches startup, diagnoses & auto-repairs on failure, and retries."""
        def _emit(msg: str) -> None:
            if on_log:
                on_log(msg)

        use_temp = temp_dir
        last_reason = ""

        for attempt in range(1, max(1, max_attempts) + 1):
            started_at = time.time()
            res = self.launcher.launch_account(
                account=account,
                place_id=place_id,
                job_id=job_id,
                private_code=private_code,
                launch_home_only=launch_home_only,
                custom_roblox_path=custom_roblox_path,
                rename_window_title=rename_window_title,
                temp_dir=use_temp,
            )
            if not res.success:
                last_reason = res.message
                if "hết hạn" in res.message.lower() or "401" in res.message:
                    return False, None, res.message
                if attempt < max_attempts:
                    _emit(f"🩺 [{attempt}/{max_attempts}] Lỗi khi gọi mở @{account.username}: {res.message} → Đang tự sửa & thử lại...")
                    self._flush_dns()
                    self.launcher.prepare_clean_auth_state()
                    time.sleep(2.0)
                    continue
                return False, None, res.message

            if not res.pid:
                return True, None, res.message

            _emit(f"⏳ Đang theo dõi khởi chạy @{account.username} (PID {res.pid})...")
            ok_started, fail_hint = self.wait_and_verify_startup(res.pid, started_at, timeout_seconds=18.0)
            if ok_started:
                return True, res.pid, f"@{account.username} đã lên cửa sổ game ổn định (PID {res.pid})"

            # Startup failed -> Diagnose & Auto-Repair!
            diag = self.diagnose_and_repair(
                account=account,
                pid=res.pid,
                fail_hint=fail_hint,
                started_at=started_at,
                custom_roblox_path=custom_roblox_path,
                attempt=attempt,
            )
            last_reason = f"{diag.reason_vi} ({diag.fix_applied_vi})"
            _emit(f"🩺 [Tự chẩn đoán lần {attempt}/{max_attempts} — @{account.username}] Nguyên nhân: {diag.reason_vi}")
            _emit(f"🔧 [Đã tự sửa] {diag.fix_applied_vi}")

            if diag.fallback_default_temp:
                use_temp = None

            if not diag.should_retry:
                return False, None, last_reason

            if attempt < max_attempts:
                _emit(f"🔄 Đang tự động mở lại @{account.username} (lần {attempt + 1}/{max_attempts})...")
                time.sleep(2.0)

        return False, None, f"Đã tự sửa và thử mở lại {max_attempts} lần nhưng chưa lên: {last_reason}"
