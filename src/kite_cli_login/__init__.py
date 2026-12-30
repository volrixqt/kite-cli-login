"""Log in to Zerodha Kite the way Zerodha's kite-cli does, for use with the official kiteconnect library."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import struct
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import quote

import requests

__version__ = "0.1.1"
__all__ = ["API_KEY", "API_URL", "Challenge", "KiteLogin", "KiteLoginError", "Session", "login", "totp_now"]

API_KEY = "kitecli"
API_URL = "https://api-mobile.kite.trade"
IST = timezone(timedelta(hours=5, minutes=30))

LABELS = {
    "app_code": "Code from the Kite mobile app",
    "sms": "SMS or email OTP",
    "totp": "Code from your authenticator app",
    "pin": "PIN",
}


class KiteLoginError(Exception):
    """Kite refused the login, or couldn't be reached. Never contains the password, code or token."""

    def __init__(self, message: str, error_type: str | None = None, status: int | None = None) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.status = status


@dataclass(frozen=True)
class Challenge:
    """Kite accepted the password and wants a verification code."""

    user_id: str
    request_id: str = field(repr=False)
    method: str
    methods: tuple[str, ...]
    user_name: str | None = None

    @property
    def prompt(self) -> str:
        return LABELS.get(self.method, self.method)


@dataclass(frozen=True)
class Session:
    """A logged-in Kite session. Anyone with `access_token` can trade on the account until it expires."""

    user_id: str
    access_token: str = field(repr=False)
    user_name: str | None = None
    expires_at: datetime | None = None
    api_key: str = API_KEY
    api_url: str = API_URL

    def kite(self, **options: Any) -> Any:
        """An official `KiteConnect` client using this session and kite-cli's API. Options are passed on to it."""
        from kiteconnect import KiteConnect

        options.setdefault("root", self.api_url)
        return KiteConnect(api_key=self.api_key, access_token=self.access_token, **options)

    def ticker(self, **options: Any) -> Any:
        """An official `KiteTicker` using this session. Options are passed on to it."""
        from kiteconnect import KiteTicker

        return KiteTicker(self.api_key, self.access_token, **options)


class KiteLogin:
    """The login one step at a time: `start`, `send_code` if the code comes by SMS, then `finish`.

    `app_uuid` identifies this installation to Kite. Pass the same saved UUID each time to look like
    one installation; without it, each `KiteLogin` makes a new one.
    """

    def __init__(
        self,
        user_id: str,
        *,
        app_uuid: str | None = None,
        api_url: str = API_URL,
        timeout: float = 15,
        http: requests.Session | None = None,
    ) -> None:
        self.user_id = (user_id or "").strip().upper()
        if not self.user_id:
            raise ValueError("Enter your Kite user ID.")
        self.app_uuid = str(uuid.UUID(app_uuid)) if app_uuid else str(uuid.uuid4())
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout
        self._http = http or requests.Session()

    def start(self, password: str) -> Challenge:
        """Send the password. Kite answers with the ways it can verify the login."""
        if not password:
            raise ValueError("Enter your Kite password.")
        data = self._post(("login",), {"password": password})
        request_id = data.get("request_id")
        default = str(data.get("twofa_type") or "")
        offered = data.get("twofa_types")
        methods = [str(item) for item in offered] if isinstance(offered, list) else []
        if default and default not in methods:
            methods.insert(0, default)
        if not isinstance(request_id, str) or not request_id or not methods:
            raise KiteLoginError("Kite didn't ask for a verification code. Try again.")
        profile = data.get("profile")
        return Challenge(
            user_id=self.user_id,
            request_id=request_id,
            method=default or methods[0],
            methods=tuple(methods),
            user_name=profile.get("user_name") if isinstance(profile, dict) else None,
        )

    def send_code(self, challenge: Challenge) -> None:
        """Ask Kite to send the SMS or email OTP. Then call `finish` with method="sms"."""
        self._post(("twofa", "generate_otp"), {"request_id": challenge.request_id, "twofa_type": "sms"})

    def finish(self, challenge: Challenge, code: str, method: str | None = None) -> Session:
        """Send the verification code and get the session."""
        data = self._post(
            ("twofa",),
            {
                "request_id": challenge.request_id,
                "twofa_type": method or challenge.method,
                "twofa_value": str(code).strip(),
            },
        )
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            raise KiteLoginError("Kite didn't return an access token. Try logging in again.")
        return Session(
            user_id=self.user_id,
            access_token=token,
            user_name=data.get("user_name") or challenge.user_name,
            expires_at=_next_six_am(),
            api_url=self.api_url,
        )

    def logout(self, session: Session) -> None:
        """End the session, so its access token stops working."""
        self._send(
            "DELETE", "/session/token", params={"api_key": session.api_key, "access_token": session.access_token}
        )

    def _post(self, steps: tuple[str, ...], form: dict[str, str]) -> dict[str, Any]:
        parts = ("trusted", API_KEY, "user", self.user_id, *steps)
        data = self._send("POST", "/" + "/".join(quote(part, safe="") for part in parts), data=form)
        return data if isinstance(data, dict) else {}

    def _send(self, verb: str, path: str, **options: Any) -> Any:
        headers = {
            "X-Kite-Version": "3",
            "X-Kite-App-UUID": self.app_uuid,
            "User-Agent": f"kite-cli-login-python/{__version__}",
        }
        try:
            # Redirects are refused so the password can't be sent on to another host.
            reply = self._http.request(
                verb, self.api_url + path, headers=headers, timeout=self.timeout, allow_redirects=False, **options
            )
        except requests.RequestException as exc:
            # The original error can hold the full URL, which has the token when logging out.
            raise KiteLoginError(f"Couldn't reach Kite ({type(exc).__name__}).") from None
        try:
            body = reply.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise KiteLoginError(f"Kite sent an unexpected reply (HTTP {reply.status_code}).", status=reply.status_code)
        # Kite can report an error with HTTP 200, so check both.
        if body.get("status") != "success" or not reply.ok:
            raise KiteLoginError(
                str(body.get("message") or f"Kite refused the login (HTTP {reply.status_code})."),
                error_type=body.get("error_type"),
                status=reply.status_code,
            )
        return body.get("data")


def login(
    user_id: str,
    password: str,
    *,
    totp_secret: str | None = None,
    ask: Callable[[Challenge], str] | None = None,
    **options: Any,
) -> Session:
    """Log in with one call.

    With `totp_secret`, the code is worked out for you; external TOTP must be on in Kite. Otherwise `ask`
    is called with the challenge and must return the code. By default it asks in the terminal.
    Other options go to `KiteLogin`.
    """
    if totp_secret:
        totp_now(totp_secret)  # catches a mistyped key before a login is started
    flow = KiteLogin(user_id, **options)
    challenge = flow.start(password)
    if totp_secret:
        if "totp" not in challenge.methods:
            raise KiteLoginError("Kite didn't offer TOTP. Turn on external TOTP in Kite, or log in with a code.")
        return flow.finish(challenge, totp_now(totp_secret), "totp")
    if challenge.method == "sms":
        flow.send_code(challenge)
    return flow.finish(challenge, (ask or _ask_in_terminal)(challenge))


def totp_now(secret: str, at: float | None = None) -> str:
    """The current 6-digit code for a TOTP key."""
    key = "".join(secret.split()).replace("-", "").upper()
    try:
        raw = base64.b32decode(key + "=" * (-len(key) % 8))
    except (binascii.Error, ValueError):
        raw = b""
    if not raw:
        raise ValueError("That isn't a valid TOTP key. Use the key Kite shows when you set up external TOTP.")
    counter = int(time.time() if at is None else at) // 30
    digest = hmac.new(raw, struct.pack(">Q", counter), hashlib.sha1).digest()
    start = digest[-1] & 15
    return str((struct.unpack(">I", digest[start : start + 4])[0] & 0x7FFFFFFF) % 1_000_000).zfill(6)


def _ask_in_terminal(challenge: Challenge) -> str:
    return input(f"{challenge.prompt}: ")


def _next_six_am() -> datetime:
    now = datetime.now(IST)
    six = now.replace(hour=6, minute=0, second=0, microsecond=0)
    return six if now < six else six + timedelta(days=1)
