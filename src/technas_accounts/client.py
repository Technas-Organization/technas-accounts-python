"""Technas Accounts: your users, from your server, with the same secret as Technas Pay.

    from technas_accounts import TechnasAccounts
    accounts = TechnasAccounts()                      # reads TECHNAS_SECRET
    user = accounts.users.resolve(phone="+22890123456", proof="verified")
    check = accounts.tokens.verify(access_token)

A ``tps_test_`` secret reads the sandbox users, a ``tps_live_`` secret the production ones:
the two never mix.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Generic, List, Optional, Sequence, TypeVar

import httpx

from . import _core
from ._core import DEFAULT_BASE_URL, TechnasError, segment
from ._version import __version__
from .models import ResolvedUser, SignInConfig, TokenCheck, User, UserPage

T = TypeVar("T")
_USER_AGENT = f"technas-accounts-python/{__version__}"


@dataclass(frozen=True)
class _Call(Generic[T]):
    method: str
    path: str
    parse: Callable[[Any], T]
    body: Optional[Dict[str, Any]] = None
    query: Optional[Dict[str, str]] = None


# ── The calls, written once for the sync and the async client ────────────────────────────────

def _resolve(phone: Optional[str], email: Optional[str], proof: str) -> _Call[ResolvedUser]:
    if (phone is None) == (email is None):
        raise TechnasError("invalid_request", "Give either phone or email, not both")
    if proof not in ("verified", "none"):
        raise TechnasError("invalid_request", 'proof is "verified" or "none"')
    body: Dict[str, Any] = {"proof": proof}
    body["phone" if phone is not None else "email"] = phone if phone is not None else email
    return _Call("POST", "/v1/accounts/users/resolve", lambda d: ResolvedUser(
        id=str(d["id"]), created=bool(d.get("created")), phone=d.get("phone"), phone_verified=bool(d.get("phone_verified")),
        email=d.get("email"), email_verified=bool(d.get("email_verified"))), body)


def _get(user_id: str) -> _Call[User]:
    return _Call("GET", f"/v1/accounts/users/{segment(user_id)}", User.parse)


def _list(search: Optional[str], page: int, page_size: int) -> _Call[UserPage]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 0:
        raise TechnasError("invalid_request", "page starts at 0")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 50:
        raise TechnasError("invalid_request", "page_size is between 1 and 50")
    query = {"page": str(page), "page_size": str(page_size)}
    if search:
        query["search"] = search
    return _Call("GET", "/v1/accounts/users", lambda d: UserPage(
        total=int(d.get("total", 0)), page=int(d.get("page", 0)), page_size=int(d.get("page_size", page_size)),
        users=[User.parse(u) for u in d.get("users", [])]), query=query)


def _role_list(roles: Sequence[str]) -> List[str]:
    if isinstance(roles, str) or not all(isinstance(r, str) for r in roles):
        raise TechnasError("invalid_request", "roles is a list of names")
    return list(roles)


def _set_roles(user_id: str, roles: Sequence[str]) -> _Call[List[str]]:
    return _Call("PUT", f"/v1/accounts/users/{segment(user_id)}/roles", lambda d: list(d.get("roles", [])), {"roles": _role_list(roles)})


def _set_status(user_id: str, enabled: bool) -> _Call[bool]:
    return _Call("PUT", f"/v1/accounts/users/{segment(user_id)}/status", lambda d: bool(d.get("enabled")), {"enabled": enabled})


def _revoke(user_id: str) -> _Call[int]:
    return _Call("POST", f"/v1/accounts/users/{segment(user_id)}/sessions/revoke", lambda d: int(d.get("revoked", 0)))


def _roles() -> _Call[List[str]]:
    return _Call("GET", "/v1/accounts/roles", lambda d: list(d.get("roles", [])))


def _declare(roles: Sequence[str]) -> _Call[List[str]]:
    return _Call("PUT", "/v1/accounts/roles", lambda d: list(d.get("roles", [])), {"roles": _role_list(roles)})


def _verify(token: str) -> _Call[TokenCheck]:
    if not isinstance(token, str) or len(token) < 20:
        # A token that cannot be one never leaves your server.
        return _Call("", "", lambda _: TokenCheck(valid=False, reason="malformed"))
    return _Call("POST", "/v1/accounts/tokens/verify", lambda d: TokenCheck(
        valid=bool(d.get("valid")), reason=d.get("reason"), user_id=d.get("user_id"), client_id=d.get("client_id"),
        email=d.get("email"), email_verified=bool(d.get("email_verified")), phone=d.get("phone"),
        phone_verified=bool(d.get("phone_verified")), roles=list(d.get("roles") or []), expires_at=d.get("expires_at")), {"token": token})


def _config() -> _Call[SignInConfig]:
    return _Call("GET", "/v1/accounts/config", lambda d: SignInConfig(
        issuer=str(d.get("issuer")), client_id=str(d.get("client_id")), discovery_url=str(d.get("discovery_url")),
        authorization_endpoint=d.get("authorization_endpoint"), token_endpoint=d.get("token_endpoint"),
        jwks_uri=d.get("jwks_uri"), end_session_endpoint=d.get("end_session_endpoint"), pkce=d.get("pkce"),
        methods=list(d.get("methods") or []), redirect_uris=list(d.get("redirect_uris") or [])))


class _Base:
    def __init__(self, secret: Optional[str] = None, *, base_url: str = DEFAULT_BASE_URL, timeout: float = 30.0) -> None:
        # The secret is read at the first call: importing without environment variables breaks nothing.
        self.__raw = secret
        self.__parsed: Optional[_core.Secret] = None
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    def __repr__(self) -> str:
        return f"{type(self).__name__}(base_url={self._base_url!r})"

    def _secret(self) -> _core.Secret:
        if self.__parsed is None:
            self.__parsed = _core.parse_secret(self.__raw)
        return self.__parsed

    @property
    def test_mode(self) -> bool:
        """True with a ``tps_test_`` secret: you read and write sandbox users only."""
        return self._secret().mode == "test"

    def _request(self, call: _Call[Any]) -> Dict[str, Any]:
        return {"method": call.method, "url": self._base_url + call.path, "params": call.query, "json": call.body,
                "headers": _core.headers(self._secret(), _USER_AGENT, call.body is not None)}


# ── Sync ─────────────────────────────────────────────────────────────────────────────────────

class _Users:
    def __init__(self, send: Callable[[_Call[Any]], Any]) -> None:
        self._send = send

    def resolve(self, *, phone: Optional[str] = None, email: Optional[str] = None, proof: str = "none") -> ResolvedUser:
        """The account for this phone number or e-mail in your app: found, or created.

        A phone number is only stored once verified: pass ``proof="verified"`` when YOU verified it
        (a code you sent, an inbound WhatsApp message). An e-mail may be resolved unverified.
        """
        return self._send(_resolve(phone, email, proof))

    def get(self, user_id: str) -> User:
        return self._send(_get(user_id))

    def list(self, *, search: Optional[str] = None, page: int = 0, page_size: int = 25) -> UserPage:
        return self._send(_list(search, page, page_size))

    def set_roles(self, user_id: str, roles: Sequence[str]) -> List[str]:
        """This user's app roles, exactly: adds the missing ones, removes the others. Applies at the next token."""
        return self._send(_set_roles(user_id, roles))

    def disable(self, user_id: str) -> None:
        """The user can no longer sign in and is signed out everywhere. Nothing is deleted."""
        self._send(_set_status(user_id, False))

    def enable(self, user_id: str) -> None:
        self._send(_set_status(user_id, True))

    def revoke_sessions(self, user_id: str) -> int:
        """Signs the user out everywhere. Returns how many sessions were closed."""
        return self._send(_revoke(user_id))


class _Roles:
    def __init__(self, send: Callable[[_Call[Any]], Any]) -> None:
        self._send = send

    def list(self) -> List[str]:
        return self._send(_roles())

    def declare(self, roles: Sequence[str]) -> List[str]:
        """Adds roles. Never removes one: that would take it away from every user who carries it."""
        return self._send(_declare(roles))


class _Tokens:
    def __init__(self, send: Callable[[_Call[Any]], Any]) -> None:
        self._send = send

    def verify(self, token: str) -> TokenCheck:
        """Is this access token one of YOUR users', and still valid? Never raises for a bad token."""
        return self._send(_verify(token))


class TechnasAccounts(_Base):
    """Sync client. Use ``AsyncTechnasAccounts`` under asyncio."""

    def __init__(self, secret: Optional[str] = None, *, http_client: Optional[httpx.Client] = None, **options: Any) -> None:
        super().__init__(secret, **options)
        self._http = http_client or httpx.Client(timeout=self._timeout)
        self._owns_http = http_client is None
        self.users = _Users(self._send)
        self.roles = _Roles(self._send)
        self.tokens = _Tokens(self._send)

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> "TechnasAccounts":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def config(self) -> SignInConfig:
        """What your app plugs in to sign users in (issuer, client id, discovery URL)."""
        return self._send(_config())

    def _send(self, call: _Call[T]) -> T:
        if not call.method:
            return call.parse(None)
        try:
            response = self._http.request(**self._request(call))
        except httpx.HTTPError as exc:
            raise TechnasError("unavailable", "Technas could not be reached") from exc
        return call.parse(_core.result(response.status_code, response.text, response.json))


# ── Async ────────────────────────────────────────────────────────────────────────────────────

class _AsyncUsers:
    def __init__(self, send: Callable[[_Call[Any]], Any]) -> None:
        self._send = send

    async def resolve(self, *, phone: Optional[str] = None, email: Optional[str] = None, proof: str = "none") -> ResolvedUser:
        return await self._send(_resolve(phone, email, proof))

    async def get(self, user_id: str) -> User:
        return await self._send(_get(user_id))

    async def list(self, *, search: Optional[str] = None, page: int = 0, page_size: int = 25) -> UserPage:
        return await self._send(_list(search, page, page_size))

    async def set_roles(self, user_id: str, roles: Sequence[str]) -> List[str]:
        return await self._send(_set_roles(user_id, roles))

    async def disable(self, user_id: str) -> None:
        await self._send(_set_status(user_id, False))

    async def enable(self, user_id: str) -> None:
        await self._send(_set_status(user_id, True))

    async def revoke_sessions(self, user_id: str) -> int:
        return await self._send(_revoke(user_id))


class _AsyncRoles:
    def __init__(self, send: Callable[[_Call[Any]], Any]) -> None:
        self._send = send

    async def list(self) -> List[str]:
        return await self._send(_roles())

    async def declare(self, roles: Sequence[str]) -> List[str]:
        return await self._send(_declare(roles))


class _AsyncTokens:
    def __init__(self, send: Callable[[_Call[Any]], Any]) -> None:
        self._send = send

    async def verify(self, token: str) -> TokenCheck:
        return await self._send(_verify(token))


class AsyncTechnasAccounts(_Base):
    def __init__(self, secret: Optional[str] = None, *, http_client: Optional[httpx.AsyncClient] = None, **options: Any) -> None:
        super().__init__(secret, **options)
        self._http = http_client or httpx.AsyncClient(timeout=self._timeout)
        self._owns_http = http_client is None
        self.users = _AsyncUsers(self._send)
        self.roles = _AsyncRoles(self._send)
        self.tokens = _AsyncTokens(self._send)

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> "AsyncTechnasAccounts":
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.aclose()

    async def config(self) -> SignInConfig:
        return await self._send(_config())

    async def _send(self, call: _Call[T]) -> T:
        if not call.method:
            return call.parse(None)
        try:
            response = await self._http.request(**self._request(call))
        except httpx.HTTPError as exc:
            raise TechnasError("unavailable", "Technas could not be reached") from exc
        return call.parse(_core.result(response.status_code, response.text, response.json))
