"""Roblox Web API client for authentication, tickets, avatars, games, and Quick Login."""

from __future__ import annotations

import concurrent.futures
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/132.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}


class RobloxAPIError(Exception):
    """Raised when a Roblox API request fails."""


@dataclass
class RobloxUserInfo:
    user_id: int
    username: str
    display_name: str


@dataclass
class QuickLoginSession:
    code: str
    private_key: str
    status: str = "Created"
    expiration_time: str = ""


@dataclass
class ParsedGameTarget:
    place_id: str = ""
    private_code: str = ""
    job_id: str = ""


@dataclass
class GamePassItem:
    pass_id: int
    name: str
    price: int | None = None
    is_owned: bool = False


@dataclass
class BadgeItem:
    badge_id: int
    name: str
    description: str = ""
    is_owned: bool = False
    awarded_date: str = ""


@dataclass
class InventoryItem:
    asset_id: int
    name: str
    asset_type: str = ""
    rap: int = 0
    is_limited: bool = False


@dataclass
class AccountInspectReport:
    user_id: int
    username: str = ""
    display_name: str = ""
    created: str = ""
    robux: int | None = None
    has_premium: bool | None = None
    presence_text: str = "Không rõ"
    place_id: str = ""
    universe_id: int | None = None
    game_name: str = ""
    game_passes: list[GamePassItem] = field(default_factory=list)
    badges: list[BadgeItem] = field(default_factory=list)
    collectibles: list[InventoryItem] = field(default_factory=list)
    avatar_items: list[InventoryItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def normalize_cookie(raw_text: str) -> str:
    """Extracts and cleans a .ROBLOSECURITY cookie from various pasted formats.

    Supports:
    - Raw cookie value (`_|WARNING:-DO-NOT-SHARE-THIS...`)
    - `.ROBLOSECURITY=_|WARNING:...;`
    - `username:password:_|WARNING:...`
    - Quoted strings
    """
    text = raw_text.strip().strip('"').strip("'")
    if not text:
        return ""

    # If pasted as full cookie header or key=value
    match_kv = re.search(r"\.ROBLOSECURITY\s*=\s*([^;\s]+)", text, re.IGNORECASE)
    if match_kv:
        text = match_kv.group(1).strip().strip('"').strip("'")

    # If pasted as user:pass:cookie format containing _|WARNING:
    warning_idx = text.find("_|WARNING:")
    if warning_idx > 0:
        text = text[warning_idx:]

    # Trim trailing semicolon or whitespace
    text = text.split(";")[0].strip()
    return text


def parse_game_input(raw_input: str) -> ParsedGameTarget:
    """Parses a Place ID, Roblox game URL, or Private Server URL."""
    text = raw_input.strip()
    if not text:
        return ParsedGameTarget()

    # Pure numeric Place ID
    if text.isdigit():
        return ParsedGameTarget(place_id=text)

    place_id = ""
    private_code = ""
    job_id = ""

    # Extract /games/<place_id>
    m_game = re.search(r"/games/(\d+)", text)
    if m_game:
        place_id = m_game.group(1)

    # Parse query parameters if URL
    try:
        parsed = urllib.parse.urlparse(text)
        qs = urllib.parse.parse_qs(parsed.query)
        if not place_id and "placeId" in qs:
            place_id = qs["placeId"][0]
        for key in ("privateServerLinkCode", "linkCode", "code"):
            if key in qs and qs[key]:
                private_code = qs[key][0]
                break
        if "gameInstanceId" in qs and qs["gameInstanceId"]:
            job_id = qs["gameInstanceId"][0]
    except Exception:
        pass

    # Fallback: first long digit sequence (6+ digits)
    if not place_id:
        m_num = re.search(r"\b(\d{5,})\b", text)
        if m_num:
            place_id = m_num.group(1)

    return ParsedGameTarget(
        place_id=place_id.strip(),
        private_code=private_code.strip(),
        job_id=job_id.strip(),
    )


class RobloxAPI:
    """Synchronous HTTP client wrapper for Roblox web endpoints."""

    def __init__(self, timeout: float = 15.0) -> None:
        self.timeout = timeout

    def _client(self, cookie: str | None = None, extra_headers: dict[str, str] | None = None) -> httpx.Client:
        headers = dict(DEFAULT_HEADERS)
        if extra_headers:
            headers.update(extra_headers)
        cookies = {".ROBLOSECURITY": cookie} if cookie else None
        return httpx.Client(
            headers=headers,
            cookies=cookies,
            timeout=self.timeout,
            follow_redirects=True,
        )

    def _post_with_csrf(
        self,
        client: httpx.Client,
        url: str,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        headers = {"Content-Type": "application/json"}
        if extra_headers:
            headers.update(extra_headers)

        resp = client.post(url, json=json_body if json_body is not None else {}, headers=headers)
        csrf = resp.headers.get("x-csrf-token")
        if resp.status_code == 403 and csrf:
            headers["x-csrf-token"] = csrf
            resp = client.post(url, json=json_body if json_body is not None else {}, headers=headers)
        return resp

    def validate_cookie(self, cookie: str) -> RobloxUserInfo:
        """Checks if .ROBLOSECURITY is valid and returns authenticated user info."""
        clean = normalize_cookie(cookie)
        if not clean:
            raise RobloxAPIError("Cookie trống hoặc không hợp lệ.")

        try:
            with self._client(cookie=clean) as client:
                resp = client.get("https://users.roblox.com/v1/users/authenticated")
        except httpx.HTTPError as exc:
            raise RobloxAPIError(f"Lỗi kết nối tới Roblox: {exc}") from exc

        if resp.status_code == 401:
            raise RobloxAPIError("Cookie đã hết hạn hoặc không hợp lệ (401 Unauthorized).")
        if resp.status_code != 200:
            raise RobloxAPIError(f"Không thể xác thực cookie (HTTP {resp.status_code}).")

        data = resp.json()
        return RobloxUserInfo(
            user_id=int(data["id"]),
            username=str(data["name"]),
            display_name=str(data.get("displayName") or data["name"]),
        )

    def fetch_avatar_headshot(self, user_id: int, save_path: Path) -> str:
        """Downloads a 150x150 circular avatar headshot PNG and saves to disk. Returns URL."""
        url = (
            f"https://thumbnails.roblox.com/v1/users/avatar-headshot"
            f"?userIds={user_id}&size=150x150&format=Png&isCircular=true"
        )
        try:
            with self._client() as client:
                resp = client.get(url)
                if resp.status_code != 200:
                    return ""
                items = resp.json().get("data") or []
                if not items:
                    return ""
                img_url = items[0].get("imageUrl") or ""
                if not img_url:
                    return ""
                img_resp = client.get(img_url)
                if img_resp.status_code == 200 and img_resp.content:
                    save_path.parent.mkdir(parents=True, exist_ok=True)
                    save_path.write_bytes(img_resp.content)
                    return img_url
        except Exception:
            return ""
        return ""

    def get_auth_ticket(self, cookie: str) -> str:
        """Requests a single-use Roblox Authentication Ticket for launching RobloxPlayerBeta."""
        clean = normalize_cookie(cookie)
        if not clean:
            raise RobloxAPIError("Tài khoản chưa có cookie hợp lệ.")

        extra_headers = {
            "Referer": "https://www.roblox.com/",
            "Origin": "https://www.roblox.com",
            "User-Agent": DEFAULT_HEADERS["User-Agent"],
        }
        try:
            with self._client(cookie=clean, extra_headers=extra_headers) as client:
                resp = self._post_with_csrf(
                    client,
                    "https://auth.roblox.com/v1/authentication-ticket",
                    json_body={},
                    extra_headers=extra_headers,
                )
        except httpx.HTTPError as exc:
            raise RobloxAPIError(f"Lỗi mạng khi lấy Auth Ticket: {exc}") from exc

        if resp.status_code == 401:
            raise RobloxAPIError("Cookie đã hết hạn! Vui lòng cập nhật lại cookie cho tài khoản này.")
        if resp.status_code != 200:
            raise RobloxAPIError(
                f"Roblox từ chối cấp Auth Ticket (HTTP {resp.status_code}): {resp.text[:200]}"
            )

        ticket = resp.headers.get("rbx-authentication-ticket")
        if not ticket:
            raise RobloxAPIError("Không tìm thấy rbx-authentication-ticket trong phản hồi từ Roblox.")
        return ticket

    def fetch_game_info(self, place_id: str) -> dict[str, Any]:
        """Fetches display name and playing count for a Roblox Place ID."""
        if not place_id.isdigit():
            raise RobloxAPIError("Place ID phải là chuỗi số.")
        try:
            with self._client() as client:
                u_resp = client.get(f"https://apis.roblox.com/universes/v1/places/{place_id}/universe")
                if u_resp.status_code != 200:
                    return {"place_id": place_id, "name": f"Place {place_id}", "playing": 0}
                universe_id = u_resp.json().get("universeId")
                if not universe_id:
                    return {"place_id": place_id, "name": f"Place {place_id}", "playing": 0}
                g_resp = client.get(f"https://games.roblox.com/v1/games?universeIds={universe_id}")
                if g_resp.status_code == 200:
                    data = g_resp.json().get("data") or []
                    if data:
                        return {
                            "place_id": place_id,
                            "universe_id": universe_id,
                            "name": str(data[0].get("name") or f"Place {place_id}"),
                            "playing": int(data[0].get("playing") or 0),
                        }
        except Exception:
            pass
        return {"place_id": place_id, "name": f"Place {place_id}", "playing": 0}

    # --- Roblox Official Quick Login (Cross-Device 6-character code) ---

    def create_quick_login(self) -> QuickLoginSession:
        """Creates a 6-character Roblox Quick Login code (no password needed)."""
        headers = {
            "Origin": "https://www.roblox.com",
            "Referer": "https://www.roblox.com/login",
        }
        try:
            with self._client(extra_headers=headers) as client:
                resp = self._post_with_csrf(
                    client,
                    "https://apis.roblox.com/auth-token-service/v1/login/create",
                    json_body={},
                    extra_headers=headers,
                )
        except httpx.HTTPError as exc:
            raise RobloxAPIError(f"Không thể kết nối Quick Login: {exc}") from exc

        if resp.status_code != 200:
            raise RobloxAPIError(
                f"Không tạo được mã Quick Login (HTTP {resp.status_code}). "
                f"Bạn có thể dùng cách dán Cookie thay thế."
            )

        data = resp.json()
        code = str(data.get("code") or "")
        private_key = str(data.get("privateKey") or "")
        if not code or not private_key:
            raise RobloxAPIError("Phản hồi Quick Login thiếu mã code.")
        return QuickLoginSession(
            code=code,
            private_key=private_key,
            status=str(data.get("status") or "Created"),
            expiration_time=str(data.get("expirationTime") or ""),
        )

    def poll_quick_login_status(self, session: QuickLoginSession) -> str:
        """Checks current status of a Quick Login session."""
        headers = {
            "Origin": "https://www.roblox.com",
            "Referer": "https://www.roblox.com/login",
        }
        try:
            with self._client(extra_headers=headers) as client:
                resp = self._post_with_csrf(
                    client,
                    "https://apis.roblox.com/auth-token-service/v1/login/status",
                    json_body={"code": session.code, "privateKey": session.private_key},
                    extra_headers=headers,
                )
        except httpx.HTTPError as exc:
            raise RobloxAPIError(f"Lỗi kiểm tra trạng thái Quick Login: {exc}") from exc

        if resp.status_code == 404:
            return "Expired"
        if resp.status_code != 200:
            return session.status

        data = resp.json()
        status = str(data.get("status") or session.status)
        session.status = status
        return status

    def redeem_quick_login(self, session: QuickLoginSession) -> str:
        """Exchanges a Validated Quick Login session for a .ROBLOSECURITY cookie."""
        headers = {
            "Origin": "https://www.roblox.com",
            "Referer": "https://www.roblox.com/login",
        }
        try:
            with self._client(extra_headers=headers) as client:
                resp = self._post_with_csrf(
                    client,
                    "https://auth.roblox.com/v2/login",
                    json_body={
                        "ctype": "AuthToken",
                        "cvalue": session.code,
                        "password": session.private_key,
                    },
                    extra_headers=headers,
                )
                cookie = resp.cookies.get(".ROBLOSECURITY") or client.cookies.get(".ROBLOSECURITY")
                if not cookie:
                    # Fallback: scan Set-Cookie headers
                    for sc in resp.headers.get_list("set-cookie"):
                        m = re.search(r"\.ROBLOSECURITY=([^;]+)", sc)
                        if m:
                            cookie = m.group(1)
                            break
        except httpx.HTTPError as exc:
            raise RobloxAPIError(f"Lỗi hoàn tất Quick Login: {exc}") from exc

        if not cookie:
            raise RobloxAPIError(
                f"Quick Login đã xác nhận nhưng không lấy được cookie (HTTP {resp.status_code})."
            )
        return normalize_cookie(cookie)

    # --- Official Account & Per-Game Inspector (GamePasses, Badges, Robux, Inventory) ---

    def inspect_account(
        self,
        cookie: str,
        user_id: int,
        place_id: str = "",
    ) -> AccountInspectReport:
        """Inspects an account's Robux, Premium, Presence, Inventory, and per-game GamePasses & Badges in parallel."""
        clean = normalize_cookie(cookie)
        report = AccountInspectReport(user_id=user_id, place_id=place_id.strip())
        req_timeout = 6.0

        def _fetch_profile() -> None:
            try:
                with self._client(cookie=clean) as c:
                    r = c.get(f"https://users.roblox.com/v1/users/{user_id}", timeout=req_timeout)
                    if r.status_code == 200:
                        ud = r.json()
                        report.username = str(ud.get("name") or "")
                        report.display_name = str(ud.get("displayName") or report.username)
                        created_raw = str(ud.get("created") or "")
                        report.created = created_raw[:10] if len(created_raw) >= 10 else created_raw
            except Exception:
                pass

        def _fetch_currency_and_premium() -> None:
            if not clean:
                return
            with self._client(cookie=clean) as c:
                try:
                    r = c.get("https://economy.roblox.com/v1/user/currency", timeout=req_timeout)
                    if r.status_code == 200:
                        report.robux = int(r.json().get("robux", 0))
                except Exception:
                    pass
                try:
                    r2 = c.get(
                        f"https://premiumfeatures.roblox.com/v1/users/{user_id}/validate-membership",
                        timeout=req_timeout,
                    )
                    if r2.status_code == 200:
                        report.has_premium = r2.text.strip().lower() == "true"
                except Exception:
                    pass

        def _fetch_presence() -> None:
            try:
                with self._client(cookie=clean) as c:
                    r = c.post(
                        "https://presence.roblox.com/v1/presence/users",
                        json={"userIds": [user_id]},
                        timeout=req_timeout,
                    )
                    if r.status_code == 200:
                        plist = r.json().get("userPresences") or []
                        if plist:
                            p = plist[0]
                            ptype = int(p.get("userPresenceType", 0))
                            last_loc = str(p.get("lastLocation") or "")
                            if ptype == 2:
                                report.presence_text = f"Đang chơi: {last_loc or 'Trong game'}"
                            elif ptype == 1:
                                report.presence_text = "Đang Online (Web)"
                            elif ptype == 3:
                                report.presence_text = "Đang mở Roblox Studio"
                            else:
                                report.presence_text = "Offline"
            except Exception:
                pass

        def _fetch_collectibles_and_avatar() -> None:
            with self._client(cookie=clean) as c:
                try:
                    r_col = c.get(
                        f"https://inventory.roblox.com/v1/users/{user_id}/assets/collectibles?limit=100",
                        timeout=req_timeout,
                    )
                    if r_col.status_code == 200:
                        for item in r_col.json().get("data") or []:
                            rap_val = item.get("recentAveragePrice")
                            report.collectibles.append(
                                InventoryItem(
                                    asset_id=int(item.get("assetId", 0)),
                                    name=str(item.get("name") or "Limited Item"),
                                    asset_type="Limited",
                                    rap=int(rap_val) if isinstance(rap_val, (int, float)) else 0,
                                    is_limited=True,
                                )
                            )
                        report.collectibles.sort(key=lambda x: -x.rap)
                except Exception:
                    pass

                try:
                    asset_types = (
                        "Hat,HairAccessory,FaceAccessory,NeckAccessory,"
                        "ShoulderAccessory,FrontAccessory,BackAccessory,WaistAccessory,Gear"
                    )
                    r_inv = c.get(
                        f"https://inventory.roblox.com/v2/users/{user_id}/inventory"
                        f"?assetTypes={asset_types}&limit=100&sortOrder=Desc",
                        timeout=req_timeout,
                    )
                    if r_inv.status_code == 200:
                        for item in r_inv.json().get("data") or []:
                            report.avatar_items.append(
                                InventoryItem(
                                    asset_id=int(item.get("assetId", 0)),
                                    name=str(item.get("assetName") or item.get("name") or "Vật phẩm"),
                                    asset_type=str(item.get("assetType") or "Phụ kiện"),
                                    is_limited=False,
                                )
                            )
                except Exception:
                    pass

        def _fetch_game_passes(uni: int) -> None:
            try:
                with self._client(cookie=clean) as c:
                    cursor = ""
                    for _ in range(3):
                        gp_url = (
                            f"https://apis.roblox.com/game-passes/v1/universes/{uni}/game-passes"
                            f"?passView=Full&pageSize=100"
                        )
                        if cursor:
                            gp_url += f"&cursor={urllib.parse.quote(cursor, safe='')}"
                        r_gp = c.get(gp_url, timeout=8.0)
                        if r_gp.status_code != 200:
                            break
                        gp_json = r_gp.json()
                        for item in gp_json.get("gamePasses") or []:
                            pass_id = int(item.get("id", 0))
                            name = str(item.get("name") or f"Pass #{pass_id}")
                            price_val = item.get("price")
                            price = int(price_val) if isinstance(price_val, (int, float)) else None
                            owned = bool(item.get("isOwned", False))
                            report.game_passes.append(
                                GamePassItem(
                                    pass_id=pass_id,
                                    name=name,
                                    price=price,
                                    is_owned=owned,
                                )
                            )
                        cursor = str(gp_json.get("nextPageCursor") or "")
                        if not cursor:
                            break
                    report.game_passes.sort(key=lambda x: (not x.is_owned, -(x.price or 0), x.name.lower()))
            except Exception:
                report.warnings.append("Không tải được danh sách GamePass của game này.")

        def _fetch_game_badges(uni: int) -> None:
            try:
                with self._client(cookie=clean) as c:
                    all_badges: list[BadgeItem] = []
                    cursor = ""
                    for _ in range(3):
                        bg_url = f"https://badges.roblox.com/v1/universes/{uni}/badges?limit=100&sortOrder=Asc"
                        if cursor:
                            bg_url += f"&cursor={urllib.parse.quote(cursor, safe='')}"
                        r_bg = c.get(bg_url, timeout=8.0)
                        if r_bg.status_code != 200:
                            break
                        bg_json = r_bg.json()
                        for b in bg_json.get("data") or []:
                            all_badges.append(
                                BadgeItem(
                                    badge_id=int(b.get("id", 0)),
                                    name=str(b.get("displayName") or b.get("name") or "Badge"),
                                    description=str(b.get("displayDescription") or b.get("description") or ""),
                                )
                            )
                        cursor = str(bg_json.get("nextPageCursor") or "")
                        if not cursor:
                            break

                    awarded_map: dict[int, str] = {}
                    for i in range(0, len(all_badges), 50):
                        chunk = all_badges[i : i + 50]
                        ids_param = ",".join(str(b.badge_id) for b in chunk)
                        try:
                            r_aw = c.get(
                                f"https://badges.roblox.com/v1/users/{user_id}/badges/awarded-dates"
                                f"?badgeIds={ids_param}",
                                timeout=req_timeout,
                            )
                            if r_aw.status_code == 200:
                                for aw in r_aw.json().get("data") or []:
                                    bid = int(aw.get("badgeId", 0))
                                    adate = str(aw.get("awardedDate") or "")
                                    awarded_map[bid] = adate[:10] if len(adate) >= 10 else adate
                        except Exception:
                            continue

                    for b in all_badges:
                        if b.badge_id in awarded_map:
                            b.is_owned = True
                            b.awarded_date = awarded_map[b.badge_id]

                    all_badges.sort(key=lambda x: (not x.is_owned, x.name.lower()))
                    report.badges = all_badges
            except Exception:
                report.warnings.append("Không tải được danh sách Huy hiệu (Badges) của game này.")

        def _fetch_game_name(uni: int, pid: str) -> None:
            try:
                with self._client(cookie=clean) as c:
                    r_g = c.get(f"https://games.roblox.com/v1/games?universeIds={uni}", timeout=req_timeout)
                    if r_g.status_code == 200:
                        gdata = r_g.json().get("data") or []
                        if gdata:
                            report.game_name = str(gdata[0].get("name") or f"Place {pid}")
            except Exception:
                pass

        # Resolve Universe ID first if Place ID was provided
        pid = place_id.strip()
        if pid and pid.isdigit():
            try:
                with self._client(cookie=clean) as c:
                    r_uni = c.get(
                        f"https://apis.roblox.com/universes/v1/places/{pid}/universe",
                        timeout=req_timeout,
                    )
                    if r_uni.status_code == 200:
                        uni_id = r_uni.json().get("universeId")
                        if uni_id:
                            report.universe_id = int(uni_id)
            except Exception:
                report.warnings.append("Không lấy được Universe ID của game.")

        tasks = [
            _fetch_profile,
            _fetch_currency_and_premium,
            _fetch_presence,
            _fetch_collectibles_and_avatar,
        ]
        if report.universe_id:
            uni = report.universe_id
            tasks.extend([
                lambda u=uni: _fetch_game_name(u, pid),
                lambda u=uni: _fetch_game_passes(u),
                lambda u=uni: _fetch_game_badges(u),
            ])

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            futs = [pool.submit(fn) for fn in tasks]
            concurrent.futures.wait(futs)

        return report
