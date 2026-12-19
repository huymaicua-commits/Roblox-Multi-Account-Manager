"""Encrypted local storage for accounts, recent games, and app settings."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.crypto_dpapi import decrypt_string, encrypt_string


@dataclass
class Account:
    user_id: int
    username: str
    display_name: str
    cookie: str  # Kept in memory; encrypted via Windows DPAPI on disk
    group: str = "Mặc định"
    note: str = ""
    avatar_url: str = ""
    valid: bool = True
    last_checked: float = 0.0
    last_launched: float = 0.0
    added_at: float = field(default_factory=time.time)

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "username": self.username,
            "display_name": self.display_name,
            "cookie_enc": encrypt_string(self.cookie),
            "group": self.group,
            "note": self.note,
            "avatar_url": self.avatar_url,
            "valid": self.valid,
            "last_checked": self.last_checked,
            "last_launched": self.last_launched,
            "added_at": self.added_at,
        }

    @classmethod
    def from_storage_dict(cls, data: dict[str, Any]) -> Account:
        cookie = ""
        enc = data.get("cookie_enc", "")
        if enc:
            try:
                cookie = decrypt_string(enc)
            except Exception:
                cookie = ""
        return cls(
            user_id=int(data.get("user_id", 0)),
            username=str(data.get("username", "Unknown")),
            display_name=str(data.get("display_name", data.get("username", "Unknown"))),
            cookie=cookie,
            group=str(data.get("group", "Mặc định")),
            note=str(data.get("note", "")),
            avatar_url=str(data.get("avatar_url", "")),
            valid=bool(data.get("valid", True)) and bool(cookie),
            last_checked=float(data.get("last_checked", 0.0)),
            last_launched=float(data.get("last_launched", 0.0)),
            added_at=float(data.get("added_at", time.time())),
        )


@dataclass
class SavedGame:
    place_id: str
    name: str
    job_id: str = ""
    private_code: str = ""
    last_used: float = field(default_factory=time.time)


@dataclass
class AppSettings:
    multi_instance_enabled: bool = True
    launch_delay_seconds: float = 4.0
    last_place_id: str = ""
    last_job_id: str = ""
    last_private_link: str = ""
    custom_roblox_path: str = ""
    auto_tile_after_batch: bool = False
    rename_window_title: bool = True
    use_app_drive_temp: bool = True
    auto_clean_logs_on_start: bool = False
    auto_clean_logs_on_exit: bool = True
    auto_trim_ram: bool = True
    auto_low_priority: bool = True
    continuous_anti_lag: bool = True
    keep_alive_auto_rejoin: bool = False
    auto_heal_launch: bool = True
    low_spec_fps: int = 15
    saved_games: list[dict[str, Any]] = field(default_factory=list)


class DataStore:
    """Manages reading/writing encrypted account data and app settings."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.data_dir = base_dir / "data"
        self.avatars_dir = self.data_dir / "avatars"
        self.accounts_file = self.data_dir / "accounts.json"
        self.settings_file = self.data_dir / "settings.json"

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.avatars_dir.mkdir(parents=True, exist_ok=True)

        self.accounts: list[Account] = []
        self.settings: AppSettings = AppSettings()

        self.load()

    def load(self) -> None:
        # Load settings
        if self.settings_file.exists():
            try:
                raw = json.loads(self.settings_file.read_text(encoding="utf-8"))
                known_fields = {f.name for f in AppSettings.__dataclass_fields__.values()}
                filtered = {k: v for k, v in raw.items() if k in known_fields}
                self.settings = AppSettings(**filtered)
            except Exception:
                self.settings = AppSettings()

        # Load accounts
        self.accounts = []
        if self.accounts_file.exists():
            try:
                raw_list = json.loads(self.accounts_file.read_text(encoding="utf-8"))
                if isinstance(raw_list, list):
                    for item in raw_list:
                        if isinstance(item, dict):
                            self.accounts.append(Account.from_storage_dict(item))
            except Exception:
                self.accounts = []

    def save_accounts(self) -> None:
        payload = [acc.to_storage_dict() for acc in self.accounts]
        tmp = self.accounts_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.accounts_file)

    def save_settings(self) -> None:
        payload = asdict(self.settings)
        tmp = self.settings_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.settings_file)

    def upsert_account(self, account: Account) -> tuple[Account, bool]:
        """Adds a new account or updates an existing one by user_id. Returns (account, is_new)."""
        for idx, existing in enumerate(self.accounts):
            if existing.user_id == account.user_id:
                account.group = existing.group if account.group == "Mặc định" else account.group
                account.note = existing.note if not account.note else account.note
                account.added_at = existing.added_at
                self.accounts[idx] = account
                self.save_accounts()
                return account, False
        self.accounts.append(account)
        self.save_accounts()
        return account, True

    def delete_account(self, user_id: int) -> bool:
        before = len(self.accounts)
        self.accounts = [a for a in self.accounts if a.user_id != user_id]
        if len(self.accounts) != before:
            self.save_accounts()
            return True
        return False

    def get_account(self, user_id: int) -> Account | None:
        for acc in self.accounts:
            if acc.user_id == user_id:
                return acc
        return None

    def get_groups(self) -> list[str]:
        groups = {"Mặc định"}
        for acc in self.accounts:
            if acc.group.strip():
                groups.add(acc.group.strip())
        return sorted(groups)

    def add_recent_game(self, place_id: str, name: str) -> None:
        place_id = place_id.strip()
        if not place_id:
            return
        games = [g for g in self.settings.saved_games if str(g.get("place_id")) != place_id]
        games.insert(
            0,
            {
                "place_id": place_id,
                "name": name or f"Place {place_id}",
                "last_used": time.time(),
            },
        )
        self.settings.saved_games = games[:15]
        self.save_settings()

    def avatar_path(self, user_id: int) -> Path:
        return self.avatars_dir / f"{user_id}.png"
