"""Read the portal's session on the server. No player passwords or point writes (C5)."""

from dataclasses import dataclass
import http.client
import json
import re
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request


SESSION_ID = re.compile(r"[A-Za-z0-9._~-]{1,256}")
MAX_RESPONSE = 16_384


class PortalError(Exception):
    """The portal is unavailable or returned something other than its contract."""


@dataclass(frozen=True)
class Profile:
    user_id: int | str
    name: str
    points: int


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # Never forward a developer key to a redirected destination.


def read_profile(base_url, key, session_id):
    """Only an empty JSON object is an anonymous player; failures are not guests."""
    if not SESSION_ID.fullmatch(session_id) or session_id in (".", ".."):
        raise PortalError("invalid session")
    try:
        parts = urlsplit(base_url or "")
        _ = parts.port  # reject malformed/out-of-range ports
    except ValueError:
        raise PortalError("invalid portal address") from None
    local_http = parts.scheme == "http" and parts.hostname in ("127.0.0.1", "::1", "localhost")
    if (not key or (parts.scheme != "https" and not local_http) or not parts.hostname
            or parts.username or parts.password or parts.query or parts.fragment):
        raise PortalError("portal not configured")
    try:
        req = Request(f"{base_url.rstrip('/')}/api/sessions/{session_id}",
                      headers={"X-API-Key": key, "Accept": "application/json"})
        with build_opener(NoRedirect()).open(req, timeout=3) as response:
            if response.status != 200:
                raise PortalError("unexpected status")
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise PortalError("oversized response")
        data = json.loads(raw)
    except (OSError, URLError, ValueError, UnicodeError, http.client.HTTPException, RecursionError):
        raise PortalError("invalid portal response") from None
    if data == {}:
        return None
    if not isinstance(data, dict):
        raise PortalError("invalid profile")
    # Accept both the documented DTO spelling and ASP.NET's camel-case serialization.
    user_id = data.get("UserId", data.get("userId"))
    name = data.get("Name", data.get("name"))
    points = data.get("Points", data.get("points"))
    if (type(user_id) not in (int, str) or not str(user_id).strip()
            or not isinstance(name, str) or not name.strip()
            or len(name) > 256 or not name.isprintable()
            or type(points) is not int):
        raise PortalError("incomplete profile")
    return Profile(user_id, name.strip(), points)
