import hashlib
import secrets
from datetime import timedelta

from auth import (
    create_access_token,
    database_dependency,
    decode_session,
    get_password_hash,
    settings,
    user_dependency,
    verify_password,
)
from fastapi import APIRouter, HTTPException, Request, Response
from models import Session, User, utc_now
from schemas import Token, UserCreate, UserLogin
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

router = APIRouter()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


async def issue(db, response, uid):
    raw = secrets.token_urlsafe(48)
    sid = digest(raw)
    duration = timedelta(days=settings.refresh_days)
    await db.execute(delete(Session).where(Session.expires <= utc_now()))
    db.add(Session(id=sid, user_id=uid, expires=utc_now() + duration))
    await db.commit()
    response.set_cookie(
        "ff_refresh",
        raw,
        max_age=int(duration.total_seconds()),
        httponly=True,
        secure=not settings.debug,
        samesite=settings.cookie_samesite,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": create_access_token({"sub": str(uid), "sid": sid})}


@router.post("/register", response_model=Token, status_code=201)
async def register(
    user_data: UserCreate, response: Response, db: AsyncSession = database_dependency
):
    if len(user_data.password) < 8:
        raise HTTPException(400, "Use at least eight characters")
    user = User(
        email=user_data.email.lower(),
        password_hash=await run_in_threadpool(get_password_hash, user_data.password),
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(400, "Email already registered")
    return await issue(db, response, user.id)


@router.post("/login", response_model=Token)
async def login(
    user_data: UserLogin, response: Response, db: AsyncSession = database_dependency
):
    user = await db.scalar(select(User).where(User.email == user_data.email.lower()))
    if not user or not await run_in_threadpool(
        verify_password, user_data.password, user.password_hash
    ):
        raise HTTPException(401, "Invalid email or password")
    return await issue(db, response, user.id)


async def consume(request, db):
    origin = request.headers.get("origin")
    if origin and origin not in settings.cors_origins.split(","):
        raise HTTPException(403, "Unexpected origin")
    return await db.scalar(
        delete(Session)
        .where(
            Session.id == digest(request.cookies.get("ff_refresh", "")),
            Session.expires > utc_now(),
        )
        .returning(Session.user_id)
    )


@router.post("/refresh", response_model=Token)
async def refresh(
    request: Request, response: Response, db: AsyncSession = database_dependency
):
    uid = await consume(request, db)
    if not uid:
        raise HTTPException(401, "Sign in again")
    return await issue(db, response, uid)


@router.post("/logout")
async def logout(
    request: Request, response: Response, db: AsyncSession = database_dependency
):
    await consume(request, db)
    session = decode_session(
        request.headers.get("Authorization", "").removeprefix("Bearer ")
    )
    if session:
        await db.execute(
            delete(Session).where(
                Session.id == session[1], Session.user_id == session[0]
            )
        )
    await db.commit()
    response.delete_cookie(
        "ff_refresh", secure=not settings.debug, samesite=settings.cookie_samesite
    )
    return {"message": "Logged out"}


@router.get("/me")
async def get_me(user: User = user_dependency):
    return {"id": user.id, "email": user.email, "created_at": user.created_at}
