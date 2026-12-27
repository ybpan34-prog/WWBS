"""Optional GitHub API token for update requests, encrypted locally with DPAPI."""
from __future__ import annotations

import base64
import http.client
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from local_agent import _dpapi


TOKEN_FILE_VERSION = 1
TOKEN_BINDING = b"WWBS GitHub Update API Token v1"
API_RATE_LIMIT_URL = "https://api.github.com/rate_limit"
_TOKEN_PATTERN = re.compile(r"[\x21-\x7e]{20,512}\Z")


@dataclass(frozen=True)
class TokenCheckResult:
    valid: bool
    expires_at: datetime | None = None
    expiration_declared: bool = False
    limit: int | None = None
    remaining: int | None = None
    error: str = ""


@dataclass(frozen=True)
class StoredUpdateToken:
    token: str = field(default="", repr=False)
    expires_at: datetime | None = None
    expiration_declared: bool = False
    verified: bool = False


def normalize_update_token(value: object) -> str:
    """Validate a pasted token; an empty value means anonymous requests."""
    token = str(value or "").strip()
    if token[:7].lower() == "bearer ":
        token = token[7:].strip()
    if not token:
        return ""
    if not _TOKEN_PATTERN.fullmatch(token):
        raise ValueError("GitHub Token 格式无效：应为 20–512 位、不含空白字符的英文符号文本。")
    return token


def mask_update_token(token: str) -> str:
    token = str(token or "")
    if not token:
        return "未设置"
    if len(token) <= 8:
        return "已设置"
    return f"{token[:4]}…{token[-4:]}"


def is_github_api_url(url: str) -> bool:
    try:
        parts = urlsplit(str(url or ""))
        port = parts.port
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == "api.github.com" and port in (None, 443)


def authorization_header(url: str, token: object) -> str | None:
    """Only api.github.com receives the token; download CDN hosts never do."""
    try:
        token_text = normalize_update_token(token)
    except ValueError:
        return None
    if token_text and is_github_api_url(url):
        return "Bearer " + token_text
    return None


def update_request_headers(url: str, token: object, headers: dict | None = None) -> dict:
    prepared = dict(headers or {})
    authorization = authorization_header(url, token)
    if authorization:
        prepared["Authorization"] = authorization
    return prepared


def open_update_request(opener, request, *, timeout, on_invalid=None):
    """Retry a rejected authenticated GitHub GET once without modifying the original."""
    try:
        return opener(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if (exc.code != 401 or request.get_method() != "GET"
                or not request.has_header("Authorization")
                or not is_github_api_url(request.full_url)):
            raise
        exc.close()
    if on_invalid:
        on_invalid()
    headers = {k: v for k, v in request.header_items() if k.lower() != "authorization"}
    return opener(urllib.request.Request(request.full_url, headers=headers), timeout=timeout)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _local_time(value: datetime) -> str:
    return _utc(value).astimezone().strftime("%Y-%m-%d %H:%M")


def _format_duration(duration: timedelta) -> str:
    total = max(1, int(duration.total_seconds()))
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    if days:
        return f"{days} 天 {hours} 小时"
    if hours:
        return f"{hours} 小时 {minutes} 分钟"
    if minutes:
        return f"{minutes} 分钟"
    return f"{seconds} 秒"


def _parse_expiration(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    parsed = None
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            for pattern in ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S"):
                try:
                    parsed = datetime.strptime(text, pattern)
                    break
                except ValueError:
                    continue
    return _utc(parsed) if parsed is not None else None


def token_expiry_text(expires_at: datetime | None, expiration_declared: bool = False, *,
                      now: datetime | None = None) -> str:
    """Describe remaining token lifetime from GitHub's expiration header."""
    current = _utc(now or datetime.now(timezone.utc))
    if expires_at is not None:
        expires = _utc(expires_at)
        remaining = expires - current
        if remaining.total_seconds() <= 0:
            return f"已过期（有效期至 {_local_time(expires)}）"
        return f"可用时长约 {_format_duration(remaining)}（有效期至 {_local_time(expires)}）"
    if expiration_declared:
        return "已声明有效期，但 GitHub 返回的过期时间无法识别"
    return "GitHub 未返回有效期信息，请以账户设置为准"


def load_update_auth(path: Path) -> StoredUpdateToken:
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or saved.get("version") != TOKEN_FILE_VERSION:
            return StoredUpdateToken()
        protected = saved.get("protected_token")
        if not isinstance(protected, str) or not protected:
            return StoredUpdateToken()
        cipher = base64.b64decode(protected, validate=True)
        token = normalize_update_token(_dpapi(cipher, TOKEN_BINDING, decrypt=True).decode("utf-8"))
        if not token:
            return StoredUpdateToken()
    except (OSError, ValueError, TypeError, UnicodeError):
        return StoredUpdateToken()
    expires_at = None
    raw_expiry = saved.get("expires_at")
    if isinstance(raw_expiry, str) and raw_expiry:
        try:
            expires_at = _utc(datetime.fromisoformat(raw_expiry.replace("Z", "+00:00")))
        except ValueError:
            expires_at = None
    return StoredUpdateToken(
        token=token,
        expires_at=expires_at,
        expiration_declared=saved.get("expiration_declared") is True,
        verified=saved.get("verified") is True,
    )


def load_update_token(path: Path) -> str:
    saved = load_update_auth(path)
    if saved.expires_at is not None and saved.expires_at <= datetime.now(timezone.utc):
        return ""
    return saved.token


def save_update_token(path: Path, value: object, *, expires_at: datetime | None = None,
                      expiration_declared: bool = False, verified: bool = False) -> str:
    """Encrypt atomically; saving an empty value removes the stored token."""
    path = Path(path)
    token = normalize_update_token(value)
    if not token:
        path.unlink(missing_ok=True)
        return ""
    protected = base64.b64encode(_dpapi(token.encode("utf-8"), TOKEN_BINDING)).decode("ascii")
    saved: dict[str, object] = {"version": TOKEN_FILE_VERSION, "protected_token": protected}
    if verified:
        saved["verified"] = True
        saved["expiration_declared"] = bool(expiration_declared)
        if expires_at is not None:
            saved["expires_at"] = _utc(expires_at).isoformat()
    payload = json.dumps(saved, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return token


def check_update_token(token: object, *, opener=None, now: datetime | None = None) -> TokenCheckResult:
    """Ask GitHub to validate the token and return its lifetime and quota."""
    try:
        token_text = normalize_update_token(token)
    except ValueError as exc:
        return TokenCheckResult(False, error=str(exc))
    if not token_text:
        return TokenCheckResult(False, error="请输入 GitHub Token。")
    if opener is None:
        from update_routes import github_open
        opener = github_open
    headers = update_request_headers(API_RATE_LIMIT_URL, token_text, {
        "User-Agent": "WWBS/updater", "Accept": "application/vnd.github+json", "Cache-Control": "no-cache"})
    request = urllib.request.Request(API_RATE_LIMIT_URL, headers=headers)
    try:
        with opener(request, timeout=8) as response:
            raw = response.read(256 * 1024 + 1)
            expiration_header = response.headers.get("github-authentication-token-expiration")
        if len(raw) > 256 * 1024:
            raise ValueError("响应过大")
        payload = json.loads(raw.decode("utf-8"))
        resources = payload.get("resources") if isinstance(payload, dict) else None
        core = resources.get("core") if isinstance(resources, dict) else None
        if not isinstance(core, dict):
            raise ValueError("缺少 core 配额")
        limit, remaining = int(core.get("limit") or 0), int(core.get("remaining") or 0)
        if remaining <= 0:
            return TokenCheckResult(False, error="GitHub API 剩余额度不足或未知，未保存。请在额度恢复后重试。")
        if limit <= 0 or remaining > limit:
            raise ValueError("core 配额无效")
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return TokenCheckResult(False, error="Token 无效或已过期（HTTP 401），未保存。")
        message = update_error_text(exc, token_configured=True)
        return TokenCheckResult(False, error="验证失败：" + message + " 未保存。")
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        reason = getattr(exc, "reason", exc)
        return TokenCheckResult(False, error=f"无法验证 Token：网络请求失败（{reason}），未保存。")
    except (ValueError, UnicodeError, TypeError):
        return TokenCheckResult(False, error="无法验证 Token：GitHub 返回了无法识别的响应，未保存。")
    expires_at = _parse_expiration(expiration_header)
    expiration_declared = bool(str(expiration_header or "").strip())
    current = _utc(now or datetime.now(timezone.utc))
    if expires_at is not None and expires_at <= current:
        return TokenCheckResult(False, expires_at=expires_at, expiration_declared=True,
                                error="Token 已过期，未保存。")
    return TokenCheckResult(True, expires_at=expires_at, expiration_declared=expiration_declared,
                            limit=limit, remaining=remaining)


def _reset_hint(error: urllib.error.HTTPError) -> str:
    headers = error.headers
    if headers is None:
        return ""
    reset = headers.get("X-RateLimit-Reset")
    if reset:
        try:
            return f"额度将于 {datetime.fromtimestamp(int(reset)).strftime('%H:%M:%S')} 恢复。"
        except (OSError, OverflowError, ValueError):
            pass
    retry_after = headers.get("Retry-After")
    if retry_after:
        try:
            return f"请在 {int(retry_after)} 秒后重试。"
        except ValueError:
            pass
    return ""


def update_error_text(error: BaseException, *, token_configured: bool = False) -> str:
    """Translate GitHub auth/rate-limit responses into actionable messages."""
    if not isinstance(error, urllib.error.HTTPError):
        return str(error)
    headers = error.headers
    remaining = headers.get("X-RateLimit-Remaining") if headers is not None else None
    reason = str(error.reason or "")
    if error.code in (403, 429) and (remaining == "0" or error.code == 429 or "rate limit" in reason.lower()):
        hint = _reset_hint(error)
        if token_configured:
            return "当前 GitHub Token 的 API 额度已用尽。" + hint + "请等待恢复或更换 Token。"
        return ("GitHub 更新接口的匿名额度已用尽（每个 IP 每小时 60 次）。" + hint
                + "可在「设置 → GitHub Token」填写自己的 Token，将额度提升至每小时 5000 次。")
    if error.code == 401 and token_configured:
        return "GitHub Token 无效或已过期（HTTP 401），请在「设置 → GitHub Token」重新填写。"
    return str(error)
