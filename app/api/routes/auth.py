"""Google Sign-In authentication routes."""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.dependencies import require_authenticated_user
from app.config import get_settings
from app.services.auth import (
    AuthConfigurationError,
    AuthInvalidTokenError,
    AuthUser,
    create_session_token,
    verify_google_id_token,
)


router = APIRouter(prefix="/auth", tags=["auth"])


class AuthConfigResponse(BaseModel):
    """Public authentication configuration exposed to the React frontend."""

    auth_enabled: bool
    google_client_id: Optional[str] = None


class GoogleLoginRequest(BaseModel):
    """Google Identity Services credential payload."""

    credential: str = Field(min_length=1)


class AuthSessionResponse(BaseModel):
    """Issued application session token and verified user profile."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: AuthUser


class AuthMeResponse(BaseModel):
    """Current authentication state for the calling session."""

    auth_enabled: bool
    user: Optional[AuthUser] = None


@router.get("/config", response_model=AuthConfigResponse)
def get_auth_config(request: Request) -> AuthConfigResponse:
    """Return whether Google Sign-In is enabled and the public Google Client ID."""
    settings = get_settings()
    enabled = bool(getattr(request.app.state, "google_auth_enabled", False))
    client_id = getattr(request.app.state, "google_client_id", None)
    if client_id is None:
        client_id = settings.google_client_id
    return AuthConfigResponse(
        auth_enabled=enabled,
        google_client_id=client_id.strip() if enabled and client_id and client_id.strip() else None,
    )


@router.post("/google", response_model=AuthSessionResponse)
def login_with_google(request: Request, payload: GoogleLoginRequest) -> AuthSessionResponse:
    """Verify a Google ID token and issue a signed MemoraX session token."""
    if not getattr(request.app.state, "google_auth_enabled", False):
        raise HTTPException(status_code=403, detail="Google authentication is disabled.")

    settings = get_settings()
    client_id = getattr(request.app.state, "google_client_id", None)
    if client_id is None:
        client_id = settings.google_client_id
    secret_key = getattr(request.app.state, "auth_secret_key", None)
    if secret_key is None:
        secret_key = settings.auth_secret_key
    ttl_seconds = settings.auth_token_ttl_seconds
    verifier = getattr(request.app.state, "google_verifier", None)

    try:
        user = verify_google_id_token(
            credential=payload.credential,
            client_id=client_id,
            verifier=verifier,
        )
        token = create_session_token(
            user=user,
            secret_key=secret_key,
            ttl_seconds=ttl_seconds,
        )
    except AuthConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except AuthInvalidTokenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from None

    return AuthSessionResponse(
        access_token=token,
        expires_in=ttl_seconds,
        user=user,
    )


@router.get("/me", response_model=AuthMeResponse)
def get_current_user(
    request: Request,
    user: Optional[AuthUser] = Depends(require_authenticated_user),
) -> AuthMeResponse:
    """Return the authenticated user when auth is enabled, or auth_enabled=False otherwise."""
    return AuthMeResponse(
        auth_enabled=bool(getattr(request.app.state, "google_auth_enabled", False)),
        user=user,
    )


@router.post("/logout")
def logout() -> dict[str, bool]:
    """Stateless sign-out confirmation; client clears its stored Bearer token."""
    return {"logged_out": True}
