"""
Роутер для управления интеграциями пользователя.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timezone

from app.dependencies import DBSession
from core.models.user import User
from core.models.integration import Integration
from core.services.subscription_service import SubscriptionService
from app.api.auth import get_current_user

router = APIRouter(prefix="/integrations", tags=["integrations"])

class IntegrationOut(BaseModel):
    provider: str
    is_active: bool
    last_sync: Optional[datetime]

class IntegrationCreate(BaseModel):
    provider: str  # yandex_webmaster, yandex_metrika, gsc, ga4
    token: str     # OAuth-токен или API-ключ

@router.get("/", response_model=List[IntegrationOut])
async def list_integrations(
    db: DBSession,
    user: User = Depends(get_current_user)
):
    """Список подключённых интеграций пользователя."""
    # Подгружаем интеграции пользователя
    await db.refresh(user, ['integrations'])
    result = []
    for i in user.integrations:
        result.append(IntegrationOut(
            provider=i.provider,
            is_active=i.is_active,
            last_sync=i.last_sync,
        ))
    return result

@router.post("/{provider}/connect", response_model=IntegrationOut)
async def connect_integration(
    provider: str,
    payload: IntegrationCreate,
    db: DBSession,
    user: User = Depends(get_current_user)
):
    """Подключить внешний сервис (Яндекс.Вебмастер, Метрика, GSC, GA4)."""
    allowed = ["yandex_webmaster", "yandex_metrika", "gsc", "ga4"]
    if provider not in allowed:
        raise HTTPException(status_code=400, detail="Неверный провайдер")

    # Проверяем доступность интеграции по тарифу или аддонам
    sub = await SubscriptionService.get_subscription(db, user)
    if not sub:
        raise HTTPException(status_code=402, detail="Нет подписки")

    # Простейшая проверка: для некоторых интеграций нужен аддон
    if provider in ("yandex_metrika", "gsc", "ga4"):
        # Проверим аддон или тариф
        has_access = False
        if sub.plan in ("pro", "agency", "enterprise"):
            has_access = True
        else:
            # Проверим аддон
            has_access = await SubscriptionService.has_addon(db, sub, provider)
        if not has_access:
            raise HTTPException(status_code=402, detail="Эта интеграция недоступна на вашем тарифе. Приобретите аддон.")

    # Проверим, нет ли уже активной интеграции этого типа
    for i in user.integrations:
        if i.provider == provider:
            raise HTTPException(status_code=400, detail="Интеграция уже подключена")

    # Шифруем токен перед сохранением
    from core.crypto import encrypt
    encrypted = encrypt(payload.token)

    integration = Integration(
        user_id=user.id,
        provider=provider,
        credentials={"access_token": encrypted},
        is_active=True,
        last_sync=None,
    )
    db.add(integration)
    await db.commit()
    await db.refresh(integration)

    return IntegrationOut(
        provider=integration.provider,
        is_active=integration.is_active,
        last_sync=integration.last_sync,
    )

@router.delete("/{provider}")
async def disconnect_integration(
    provider: str,
    db: DBSession,
    user: User = Depends(get_current_user)
):
    """Отключить интеграцию."""
    await db.refresh(user, ['integrations'])
    for i in user.integrations:
        if i.provider == provider and i.is_active:
            i.is_active = False
            await db.commit()
            return {"message": f"Интеграция {provider} отключена"}
    raise HTTPException(status_code=404, detail="Активная интеграция не найдена")