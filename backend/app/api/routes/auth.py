from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    EPOCH_KEY,
    SESSION_COOKIE,
    active_claims,
    get_db,
    get_settings_dep,
    is_authenticated,
    revoke,
)
from app.api.ratelimit import client_ip
from app.core.config import Settings
from app.core.security import issue_session, verify_password
from app.persistence.models import AuditLog

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=256)


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response,
                settings: Settings = Depends(get_settings_dep),
                db: AsyncSession = Depends(get_db)) -> dict[str, bool]:
    client = client_ip(request)
    if not request.app.state.login_limiter.try_acquire(client):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many login attempts")
    ok = verify_password(body.password, settings.owner_password_hash.get_secret_value())
    db.add(AuditLog(actor="owner" if ok else "anonymous",
                    action="auth.login" if ok else "auth.login_failed",
                    detail={"client": client}))
    await db.commit()
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid password")
    ttl = settings.session_ttl_hours * 3600
    response.set_cookie(SESSION_COOKIE, issue_session(settings.secret_key.get_secret_value(), ttl),
                        max_age=ttl, httponly=True, samesite="strict",
                        secure=settings.cookie_secure, path="/")
    return {"authenticated": True}


@router.post("/logout")
async def logout(request: Request, response: Response,
                 settings: Settings = Depends(get_settings_dep)) -> dict[str, bool]:
    """Revokes this session server-side (a copied cookie stops working), then clears it."""
    claims = await active_claims(request.cookies.get(SESSION_COOKIE), settings,
                                 request.app.state.redis)
    if claims is not None:
        await revoke(claims, request.app.state.redis)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"authenticated": False}


@router.post("/logout-all")
async def logout_all(request: Request, response: Response,
                     settings: Settings = Depends(get_settings_dep),
                     db: AsyncSession = Depends(get_db)) -> dict[str, bool]:
    """Invalidates every session issued so far, on every device."""
    if not await is_authenticated(request.cookies.get(SESSION_COOKIE), settings,
                                  request.app.state.redis):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")
    await request.app.state.redis.set(EPOCH_KEY, f"{time.time():.3f}")
    db.add(AuditLog(actor="owner", action="auth.logout_all", detail={}))
    await db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"authenticated": False}


@router.get("/me")
async def me(request: Request, settings: Settings = Depends(get_settings_dep)) -> dict[str, bool]:
    return {"authenticated": await is_authenticated(request.cookies.get(SESSION_COOKIE),
                                                    settings, request.app.state.redis)}
