"""What the accounts API returns. Unknown fields are ignored: a newer server never breaks you."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class User:
    id: str
    name: Optional[str] = None
    email: Optional[str] = None
    email_verified: bool = False
    phone: Optional[str] = None
    phone_verified: bool = False
    enabled: bool = True
    created_at: Optional[str] = None
    #: How this user can sign in: ``email``, ``whatsapp``, ``google``, ``apple``, ``facebook``.
    methods: List[str] = field(default_factory=list)
    #: Only on ``users.get``: the app roles this user carries.
    roles: Optional[List[str]] = None
    open_sessions: Optional[int] = None
    last_activity_at: Optional[str] = None
    last_sign_in_at: Optional[str] = None

    @staticmethod
    def parse(raw: Dict[str, Any]) -> "User":
        return User(
            id=str(raw["id"]), name=raw.get("name"), email=raw.get("email"), email_verified=bool(raw.get("email_verified")),
            phone=raw.get("phone"), phone_verified=bool(raw.get("phone_verified")), enabled=bool(raw.get("enabled", True)),
            created_at=raw.get("created_at"), methods=list(raw.get("methods") or []),
            roles=list(raw["roles"]) if "roles" in raw else None, open_sessions=raw.get("open_sessions"),
            last_activity_at=raw.get("last_activity_at"), last_sign_in_at=raw.get("last_sign_in_at"),
        )


@dataclass(frozen=True)
class ResolvedUser:
    """The account for a phone number or an e-mail: found, or just created."""

    id: str
    created: bool
    phone: Optional[str] = None
    phone_verified: bool = False
    email: Optional[str] = None
    email_verified: bool = False


@dataclass(frozen=True)
class UserPage:
    total: int
    page: int
    page_size: int
    users: List[User]


@dataclass(frozen=True)
class TokenCheck:
    """``valid`` is False for an expired, malformed or foreign token (see ``reason``): not an exception."""

    valid: bool
    reason: Optional[str] = None
    user_id: Optional[str] = None
    client_id: Optional[str] = None
    email: Optional[str] = None
    email_verified: bool = False
    phone: Optional[str] = None
    phone_verified: bool = False
    roles: List[str] = field(default_factory=list)
    expires_at: Optional[int] = None


@dataclass(frozen=True)
class SignInConfig:
    """What your app plugs in to sign users in (OpenID Connect with PKCE)."""

    issuer: str
    client_id: str
    discovery_url: str
    authorization_endpoint: Optional[str] = None
    token_endpoint: Optional[str] = None
    jwks_uri: Optional[str] = None
    end_session_endpoint: Optional[str] = None
    pkce: Optional[str] = None
    methods: List[str] = field(default_factory=list)
    redirect_uris: List[str] = field(default_factory=list)
