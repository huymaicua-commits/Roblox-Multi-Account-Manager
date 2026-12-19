"""Roblox Player detection and multi-account game launcher."""

from __future__ import annotations

import os
import random
import re
import subprocess
import threading
import time
import urllib.parse
import winreg
from dataclasses import dataclass
from pathlib import Path

import psutil

from core.multi_instance import MultiInstanceManager
from core.roblox_api import RobloxAPI, RobloxAPIError
from core.storage import Account


@dataclass
class LaunchResult:
    success: bool
    pid: int | None = None
    message: str = ""


class RobloxLauncher:
    """Finds RobloxPlayerBeta.exe and launches accounts with fresh Auth Tickets."""

    def __init__(self, api: RobloxAPI, multi_mgr: MultiInstanceManager) -> None:
        self.api = api
        self.multi_mgr = multi_mgr

    @staticmethod
    def find_roblox_executable(custom_path: str = "") -> Path | None:
        """Auto-detects the latest installed RobloxPlayerBeta.exe on Windows."""
        if custom_path:
            p = Path(custom_path.strip().strip('"'))
            if p.is_file() and p.name.lower().endswith(".exe"):
                return p

        # 1. Check Windows Registry protocol handler
        reg_locations = [
            (winreg.HKEY_CURRENT_USER, r"Software\Classes\roblox-player\shell\open\command"),
            (winreg.HKEY_CLASSES_ROOT, r"roblox-player\shell\open\command"),
        ]
        for root, subkey in reg_locations:
            try:
                with winreg.OpenKey(root, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "")
                    exe_path = RobloxLauncher._extract_exe_from_command(str(val))
                    if exe_path and exe_path.is_file():
                        return exe_path
            except OSError:
                continue

        # 2. Scan %LOCALAPPDATA%\Roblox\Versions and %PROGRAMFILES(X86)%\Roblox\Versions
        candidate_roots = []
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidate_roots.append(Path(local_app) / "Roblox" / "Versions")
        prog_x86 = os.environ.get("ProgramFiles(x86)")
        if prog_x86:
            candidate_roots.append(Path(prog_x86) / "Roblox" / "Versions")
        prog = os.environ.get("ProgramFiles")
        if prog:
            candidate_roots.append(Path(prog) / "Roblox" / "Versions")

        found: list[Path] = []
        for root_dir in candidate_roots:
            if root_dir.is_dir():
                for exe in root_dir.glob("version-*/RobloxPlayerBeta.exe"):
                    if exe.is_file():
                        found.append(exe)
                for exe in root_dir.glob("RobloxPlayerBeta.exe"):
                    if exe.is_file():
                        found.append(exe)

        if found:
            found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return found[0]

        return None

    @staticmethod
    def _extract_exe_from_command(cmd: str) -> Path | None:
        m = re.search(r'"([^"]+\.exe)"', cmd, re.IGNORECASE)
        if m:
            return Path(m.group(1))
        parts = cmd.strip().split()
        if parts and parts[0].lower().endswith(".exe"):
            return Path(parts[0])
        return None

    @staticmethod
    def build_launch_uri(
        auth_ticket: str,
        place_id: str = "",
        job_id: str = "",
        private_code: str = "",
        launch_home_only: bool = False,
    ) -> str:
        """Builds a valid roblox-player:1 launch protocol URI."""
        launch_time = int(time.time() * 1000)
        tracker_id = random.randint(10000000000, 99999999999)

        if launch_home_only or not place_id.strip():
            return (
                f"roblox-player:1"
                f"+launchmode:app"
                f"+gameinfo:{auth_ticket}"
                f"+launchtime:{launch_time}"
                f"+browsertrackerid:{tracker_id}"
                f"+robloxLocale:en_us"
                f"+gameLocale:en_us"
                f"+channel:"
            )

        pid = place_id.strip()
        jid = job_id.strip()
        pcode = private_code.strip()

        if pcode:
            place_launcher = (
                f"https://assetgame.roblox.com/game/PlaceLauncher.ashx"
                f"?request=RequestPrivateGame"
                f"&browserTrackerId={tracker_id}"
                f"&placeId={pid}"
                f"&linkCode={urllib.parse.quote(pcode, safe='')}"
            )
        elif jid:
            place_launcher = (
                f"https://assetgame.roblox.com/game/PlaceLauncher.ashx"
                f"?request=RequestGameJob"
                f"&browserTrackerId={tracker_id}"
                f"&placeId={pid}"
                f"&gameId={urllib.parse.quote(jid, safe='')}"
                f"&isPlayTogetherGame=false"
            )
        else:
            place_launcher = (
                f"https://assetgame.roblox.com/game/PlaceLauncher.ashx"
                f"?request=RequestGame"
                f"&browserTrackerId={tracker_id}"
                f"&placeId={pid}"
                f"&isPlayTogetherGame=false"
            )

        encoded_launcher = urllib.parse.quote(place_launcher, safe="")
        return (
            f"roblox-player:1"
            f"+launchmode:play"
            f"+gameinfo:{auth_ticket}"
            f"+launchtime:{launch_time}"
            f"+placelauncherurl:{encoded_launcher}"
            f"+browsertrackerid:{tracker_id}"
            f"+robloxLocale:en_us"
            f"+gameLocale:en_us"
            f"+channel:"
        )

    @staticmethod
    def prepare_clean_auth_state() -> None:
        """Prevents Error Code 403 during multi-account authentication.

        1. Terminates hidden Roblox Systray zombie processes (`--launch-to-tray`) that can
           intercept new launches with stale sessions (never touches visible game windows).
        2. Removes stale `%LOCALAPPDATA%\\Roblox\\LocalStorage\\RobloxCookies.dat` so the
           new RobloxPlayerBeta.exe redeems its fresh auth ticket cleanly without colliding
           with a previous account's cookie.
        """
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if (proc.info.get("name") or "").lower() != "robloxplayerbeta.exe":
                    continue
                cmdline = proc.info.get("cmdline") or []
                if any("--launch-to-tray" in str(arg).lower() for arg in cmdline):
                    proc.terminate()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            cookies_dat = Path(local_app) / "Roblox" / "LocalStorage" / "RobloxCookies.dat"
            try:
                if cookies_dat.is_file():
                    cookies_dat.unlink()
            except OSError:
                pass

    def launch_account(
        self,
        account: Account,
        place_id: str = "",
        job_id: str = "",
        private_code: str = "",
        launch_home_only: bool = False,
        custom_roblox_path: str = "",
        rename_window_title: bool = True,
        temp_dir: Path | None = None,
    ) -> LaunchResult:
        """Obtains a fresh Auth Ticket and launches RobloxPlayerBeta.exe for the given account."""
        if not account.cookie:
            return LaunchResult(False, message=f"Tài khoản {account.username} chưa có cookie.")

        self.prepare_clean_auth_state()

        try:
            ticket = self.api.get_auth_ticket(account.cookie)
        except RobloxAPIError as exc:
            return LaunchResult(False, message=str(exc))

        uri = self.build_launch_uri(
            auth_ticket=ticket,
            place_id=place_id,
            job_id=job_id,
            private_code=private_code,
            launch_home_only=launch_home_only,
        )

        roblox_exe = self.find_roblox_executable(custom_roblox_path)
        try:
            if roblox_exe and roblox_exe.is_file():
                creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                launch_env = None
                if temp_dir is not None:
                    temp_dir.mkdir(parents=True, exist_ok=True)
                    launch_env = dict(os.environ)
                    launch_env["TEMP"] = str(temp_dir)
                    launch_env["TMP"] = str(temp_dir)
                proc = subprocess.Popen(
                    [str(roblox_exe), uri],
                    cwd=str(roblox_exe.parent),
                    env=launch_env,
                    creationflags=creation_flags,
                )
                pid = int(proc.pid)
                self.multi_mgr.register_launched_pid(pid, account.username)
                if rename_window_title:
                    threading.Thread(
                        target=self._watch_and_rename_window,
                        args=(pid, account.username),
                        daemon=True,
                    ).start()
                mode_label = "Trang chủ Roblox" if (launch_home_only or not place_id.strip()) else f"Place {place_id}"
                return LaunchResult(
                    True,
                    pid=pid,
                    message=f"Đã khởi chạy @{account.username} ({mode_label}) — PID {pid}",
                )
            else:
                # Fallback to Windows URL protocol handler
                os.startfile(uri)  # type: ignore[attr-defined]
                return LaunchResult(
                    True,
                    pid=None,
                    message=f"Đã gửi lệnh mở @{account.username} qua giao thức roblox-player:",
                )
        except Exception as exc:
            return LaunchResult(False, message=f"Không thể khởi chạy Roblox: {exc}")

    def _watch_and_rename_window(self, pid: int, username: str) -> None:
        """Waits for the Roblox window to appear and appends the username to its title."""
        deadline = time.time() + 25.0
        target_title = f"Roblox - @{username}"
        while time.time() < deadline:
            time.sleep(1.5)
            if self.multi_mgr.rename_process_window(pid, target_title):
                # Re-apply once more after game finishes loading its title
                time.sleep(4.0)
                self.multi_mgr.rename_process_window(pid, target_title)
                return
