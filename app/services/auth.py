"""Google Identity ID token verification and signed session token helpers."""

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Optional

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
import jwt
from pydantic import BaseModel


class AuthError(Exception):
    """Base error for authentication failures."""


class AuthConfigurationError(AuthError):
    """Raised when Google authentication is enabled without required configuration."""


class AuthInvalidTokenError(AuthError):
    """Raised when a Google credential or session token is invalid or expired."""


class AuthUser(BaseModel):
    """Authenticated user identity derived from a verified Google ID token."""

    sub: str
    email: str
    name: Optional[str] = None
    picture: Optional[str] = None


GoogleTokenVerifier = Callable[[str, str], Mapping[str, Any]]

_VALID_GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")


def default_google_verifier(credential: str, client_id: str) -> Mapping[str, Any]:
    """Verify a Google Identity Services ID token against Google's public certs."""
    request_adapter = google_requests.Request()
    return google_id_token.verify_oauth2_token(
        credential,
        request_adapter,
        audience=client_id,
    )


def verify_google_id_token(
    credential: str,
    client_id: Optional[str],
    verifier: Optional[GoogleTokenVerifier] = None,
) -> AuthUser:
    """Validate a Google ID token and return an AuthUser without trusting unverified claims."""
    if not client_id or not client_id.strip():
        raise AuthConfigurationError("GOOGLE_CLIENT_ID is not configured.")
    if not credential or not credential.strip():
        raise AuthInvalidTokenError("Missing Google credential token.")

    verify_fn = verifier or default_google_verifier
    try:
        claims = verify_fn(credential.strip(), client_id.strip())
    except AuthError:
        raise
    except Exception:
        raise AuthInvalidTokenError("Invalid or expired Google ID token.") from None

    if claims.get("iss") not in _VALID_GOOGLE_ISSUERS:
        raise AuthInvalidTokenError("Token issuer is not Google.")
    if claims.get("email_verified") is not True:
        raise AuthInvalidTokenError("Google account email is not verified.")

    sub = claims.get("sub")
    email = claims.get("email")
    if not isinstance(sub, str) or not sub.strip() or not isinstance(email, str) or not email.strip():
        raise AuthInvalidTokenError("Google ID token missing required subject or email claim.")

    return AuthUser(
        sub=sub.strip(),
        email=email.strip(),
        name=claims.get("name") if isinstance(claims.get("name"), str) else None,
        picture=claims.get("picture") if isinstance(claims.get("picture"), str) else None,
    )


def create_session_token(
    user: AuthUser,
    secret_key: Optional[str],
    ttl_seconds: int = 86400,
) -> str:
    """Issue a signed HS256 JWT session token for an authenticated user."""
    if not secret_key or not secret_key.strip():
        raise AuthConfigurationError("AUTH_SECRET_KEY is not configured.")

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=max(60, ttl_seconds))
    payload = {
        "sub": user.sub,
        "email": user.email,
        "name": user.name,
        "picture": user.picture,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(payload, secret_key.strip(), algorithm="HS256")


def verify_session_token(token: str, secret_key: Optional[str]) -> AuthUser:
    """Decode and validate an HS256 session token issued by MemoraX."""
    if not secret_key or not secret_key.strip():
        raise AuthConfigurationError("AUTH_SECRET_KEY is not configured.")
    if not token or not token.strip():
        raise AuthInvalidTokenError("Missing bearer session token.")

    try:
        claims = jwt.decode(
            token.strip(),
            secret_key.strip(),
            algorithms=["HS256"],
            options={"require": ["sub", "email", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError:
        raise AuthInvalidTokenError("Session token has expired. Please sign in again.") from None
    except jwt.PyJWTError:
        raise AuthInvalidTokenError("Invalid session token.") from None

    return AuthUser(
        sub=str(claims["sub"]),
        email=str(claims["email"]),
        name=claims.get("name") if isinstance(claims.get("name"), str) else None,
        picture=claims.get("picture") if isinstance(claims.get("picture"), str) else None,
    )
