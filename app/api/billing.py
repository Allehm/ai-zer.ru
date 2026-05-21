"""
Роутер биллинга: тарифы, подписки, аддоны, вебхуки.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timezone

from app.dependencies import DBSession
from core.models.user import User
from core.models.subscription import Subscription, PlanEnum, SubscriptionStatus
from core.models.addon import Addon, SubscriptionAddon
from app.api.auth import get_current_user  # добавим после реализации auth

router = APIRouter(prefix="/billing", tags=["billing"])

# ---- Схемы ----
class PlanInfo(BaseModel):
    name: str
    slug: PlanEnum
    monthly_limit: int
    price: Optional[float] = None
    features: List[str]

class AddonInfo(BaseModel):
    name: str
    slug: str
    description: str
    price_monthly: float
    price_yearly: float

class SubscriptionStatusResponse(BaseModel):
    plan: str
    status: str
    period_end: Optional[datetime]
    monthly_usage: int
    addons: List[str]

# ---- Статические данные (можно вынести в settings или БД) ----
PLANS = {
    PlanEnum.GUEST: PlanInfo(name="Гость", slug=PlanEnum.GUEST, monthly_limit=1, price=0, features=["AI анализаторы"]),
    PlanEnum.FREE: PlanInfo(name="Free", slug=PlanEnum.FREE, monthly_limit=3, price=0, features=["AI + 2 на выбор"]),
    PlanEnum.FREELANCER: PlanInfo(name="Freelancer", slug=PlanEnum.FREELANCER, monthly_limit=15, price=990, features=["Все кроме тяжелых", "Вебмастер (база)", "Метрика"]),
    PlanEnum.PRO: PlanInfo(name="Pro", slug=PlanEnum.PRO, monthly_limit=50, price=2990, features=["Все анализаторы", "Яндекс.Вебмастер+Метрика", "GSC"]),
    PlanEnum.AGENCY: PlanInfo(name="Agency", slug=PlanEnum.AGENCY, monthly_limit=200, price=7990, features=["Все интеграции", "GA4"]),
    PlanEnum.ENTERPRISE: PlanInfo(name="Enterprise", slug=PlanEnum.ENTERPRISE, monthly_limit=999999, price=None, features=["Безлимит", "Кастом"]),
}

# Это позже загрузим из БД
SAMPLE_ADDONS = [
    AddonInfo(name="Яндекс.Метрика", slug="yandex_metrika", description="Расширенная аналитика трафика", price_monthly=500, price_yearly=5000),
    AddonInfo(name="Google Search Console", slug="gsc", description="Данные из GSC", price_monthly=700, price_yearly=7000),
]

# ---- Эндпоинты ----
@router.get("/plans", response_model=List[PlanInfo])
async def get_plans():
    """Список тарифов."""
    return list(PLANS.values())

@router.get("/addons", response_model=List[AddonInfo])
async def get_addons():
    """Список доступных аддонов."""
    # В будущем — из таблицы Addon
    return SAMPLE_ADDONS

@router.get("/status", response_model=SubscriptionStatusResponse)
async def subscription_status(
    db: DBSession,
    user: User = Depends(get_current_user)
):
    """Текущая подписка пользователя."""
    sub = await db.get(Subscription, user.subscription.id if user.subscription else None)
    if not sub:
        # Создаём гостевую подписку при первом обращении (можно перенести в регистрацию)
        sub = Subscription(
            user_id=user.id,
            plan=PlanEnum.GUEST,
            status=SubscriptionStatus.ACTIVE,
            current_period_start=datetime.now(timezone.utc),
            current_period_end=datetime.now(timezone.utc).replace(year=datetime.now(timezone.utc).year + 100),
        )
        db.add(sub)
        await db.commit()
        await db.refresh(sub)

    # Собираем аддоны
    addon_slugs = []
    if hasattr(sub, 'addons') and sub.addons:
        for sa in sub.addons:
            if sa.is_active and sa.end_date > datetime.now(timezone.utc):
                addon = await db.get(Addon, sa.addon_id)
                if addon:
                    addon_slugs.append(addon.slug)

    return SubscriptionStatusResponse(
        plan=sub.plan.value,
        status=sub.status.value,
        period_end=sub.current_period_end,
        monthly_usage=sub.monthly_usage,
        addons=addon_slugs,
    )

@router.post("/subscribe/{plan}")
async def subscribe_plan(
    plan: PlanEnum,
    db: DBSession,
    user: User = Depends(get_current_user)
):
    """Оформить подписку на тариф. Возвращает ссылку на оплату."""
    # Здесь будет логика выставления счета в ЮKassa/Stripe
    # Пока заглушка: создаём или обновляем подписку в БД
    sub = await db.get(Subscription, user.subscription.id if user.subscription else None)
    now = datetime.now(timezone.utc)
    period_end = now.replace(month=now.month + 1)  # упрощённо +1 месяц

    if not sub:
        sub = Subscription(
            user_id=user.id,
            plan=plan,
            status=SubscriptionStatus.ACTIVE,
            current_period_start=now,
            current_period_end=period_end,
        )
        db.add(sub)
    else:
        sub.plan = plan
        sub.status = SubscriptionStatus.ACTIVE
        sub.current_period_start = now
        sub.current_period_end = period_end
        sub.monthly_usage = 0

    await db.commit()
    return {"message": f"Подписка {plan.value} оформлена", "payment_url": "https://payment.example.com/stub"}

@router.post("/addon/{addon_slug}")
async def purchase_addon(
    addon_slug: str,
    db: DBSession,
    user: User = Depends(get_current_user)
):
    """Купить аддон для текущей подписки."""
    sub = user.subscription
    if not sub or sub.status != SubscriptionStatus.ACTIVE:
        raise HTTPException(status_code=400, detail="Нет активной подписки")

    # Находим аддон по slug (пока в заглушке, потом из БД)
    addon = next((a for a in SAMPLE_ADDONS if a.slug == addon_slug), None)
    if not addon:
        raise HTTPException(status_code=404, detail="Аддон не найден")

    # Проверяем, нет ли уже активного
    now = datetime.now(timezone.utc)
    if hasattr(sub, 'addons'):
        for sa in sub.addons:
            if sa.is_active and sa.end_date > now and sa.addon_id:  # нужно загрузить addon
                # заглушка: считаем что slug совпадает с именем
                pass

    # Создаём запись SubscriptionAddon (пока без реальной оплаты)
    # В будущем здесь будет вызов YooKassa/Stripe и активация после оплаты
    new_addon = SubscriptionAddon(
        subscription_id=sub.id,
        addon_id=None,  # появится, когда добавим Addon в БД
        start_date=now,
        end_date=now.replace(month=now.month + 1),
        is_active=True,
    )
    db.add(new_addon)
    await db.commit()
    return {"message": f"Аддон {addon_slug} куплен", "payment_url": "https://payment.example.com/stub"}

@router.post("/yookassa/webhook")
async def yookassa_webhook():
    """Вебхук ЮKassa."""
    return {"status": "ignored"}

@router.post("/stripe/webhook")
async def stripe_webhook():
    """Вебхук Stripe."""
    return {"status": "ignored"}