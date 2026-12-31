from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from config import get_settings
from database import get_db
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from limits import rate
from models import Session, User, utc_now
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

settings = get_settings()
bearer = HTTPBearer()
access_dependency = Depends(bearer)
database_dependency = Depends(get_db)

ALGORITHM = settings.jwt_algorithm
SECRET_KEY = settings.jwt_secret
ACCESS_TOKEN_EXPIRE_MINUTES = settings.jwt_expire_minutes


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(
        plain_password.encode("utf-8"), hashed_password.encode("utf-8")
    )


def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(UTC) + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_session(token):
    if len(token) > 4096:
        return None
    try:
        data = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "sid"]},
        )
        return int(data["sub"]), str(data["sid"])
    except (InvalidTokenError, TypeError, ValueError, KeyError):
        return None


async def authenticated(token, db):
    pair = decode_session(token)
    if pair:
        return await db.scalar(
            select(User)
            .join(Session)
            .where(
                User.id == pair[0], Session.id == pair[1], Session.expires > utc_now()
            )
        )


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = access_dependency,
    db: AsyncSession = database_dependency,
) -> User:
    user = await authenticated(credentials.credentials, db)
    if not user:
        raise HTTPException(
            401, "Sign in again", headers={"WWW-Authenticate": "Bearer"}
        )
    await rate(
        request.app.state.redis,
        f"user:{user.id}",
        settings.rate_per_minute,
        read_only=request.method == "GET",
    )
    return user


user_dependency = Depends(get_current_user)
