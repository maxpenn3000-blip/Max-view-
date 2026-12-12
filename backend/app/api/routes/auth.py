from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SESSION_COOKIE, get_db, get_settings_dep, is_authenticated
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
    limiter = request.app.state.login_limiter
    if not limiter.try_acquire():
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many login attempts")
    ok = verify_password(body.password, settings.owner_password_hash.get_secret_value())
    db.add(AuditLog(actor="owner" if ok else "anonymous",
                    action="auth.login" if ok else "auth.login_failed",
                    detail={"client": request.client.host if request.client else None}))
    await db.commit()
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid password")
    ttl = settings.session_ttl_hours * 3600
    response.set_cookie(SESSION_COOKIE, issue_session(settings.secret_key.get_secret_value(), ttl),
                        max_age=ttl, httponly=True, samesite="strict",
                        secure=settings.cookie_secure, path="/")
    return {"authenticated": True}


@router.post("/logout")
async def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"authenticated": False}


@router.get("/me")
async def me(request: Request, settings: Settings = Depends(get_settings_dep)) -> dict[str, bool]:
    return {"authenticated": is_authenticated(request.cookies.get(SESSION_COOKIE), settings)}
