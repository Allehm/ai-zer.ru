"""
Аутентификация и регистрация: JWT, httpOnly cookie, OAuth Яндекс/Google.
"""
from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import datetime, timedelta, timezone
from jose import jwt, JWTError
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr
from typing import Optional
import uuid

from app.dependencies import DBSession
from core.models.user import User
from config.settings import settings

router = APIRouter(prefix="/auth", tags=["auth"])

# ---------- Утилиты ----------
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.jwt_expire_minutes)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.jwt_algorithm)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def _set_auth_cookie(response: Response, token: str):
    """Устанавливает httpOnly cookie с JWT (secure=True на проде)."""
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="lax",
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )


async def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(DBSession),
    request: Request = None,
) -> User:
    """Зависимость для получения текущего пользователя по JWT (Bearer или cookie)."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Неверный или просроченный токен",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # Пробуем взять токен из cookie, если Bearer не передан
    if not token and request:
        token = request.cookies.get("access_token")

    if not token:
        raise credentials_exception

    try:
        payload = jwt.decode(
            token, settings.secret_key, algorithms=[settings.jwt_algorithm]
        )
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == uuid.UUID(user_id)))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise credentials_exception
    return user


# ---------- Схемы ----------
class UserCreate(BaseModel):
    email: EmailStr
    password: str
    full_name: str = ""


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ---------- Эндпоинты ----------
@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: UserCreate, db: DBSession, response: Response):
    """Регистрация нового пользователя по email и паролю."""
    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Пользователь с таким email уже существует")

    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    # Сразу выдаём токен и ставим httpOnly cookie
    access_token = create_access_token(data={"sub": str(user.id)})
    _set_auth_cookie(response, access_token)

    return user


@router.post("/login", response_model=TokenResponse)
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(DBSession),
    response: Response = None,
):
    """Вход по email и паролю, возвращает JWT и ставит httpOnly cookie."""
    result = await db.execute(select(User).where(User.email == form_data.username))
    user = result.scalar_one_or_none()
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Неверный email или пароль")

    access_token = create_access_token(data={"sub": str(user.id)})
    _set_auth_cookie(response, access_token)

    return TokenResponse(access_token=access_token)


@router.post("/logout")
async def logout(response: Response):
    """Удаляет httpOnly cookie с токеном."""
    response.delete_cookie(
        key="access_token",
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return {"message": "Выход выполнен"}


@router.get("/me", response_model=UserResponse)
async def me(user: User = Depends(get_current_user)):
    """Информация о текущем пользователе."""
    return user


# Заглушки для OAuth (перенаправления на провайдера)
@router.get("/yandex/login")
async def yandex_login():
    """Редирект на Яндекс.OAuth (заглушка)."""
    return {"url": "https://oauth.yandex.ru/authorize?..."}


@router.get("/google/login")
async def google_login():
    """Редирект на Google OAuth (заглушка)."""
    return {"url": "https://accounts.google.com/o/oauth2/auth?..."}
