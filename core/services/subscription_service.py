"""
Сервис управления подписками и проверки доступа.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from core.models.user import User
from core.models.subscription import Subscription, PlanEnum
from core.models.addon import SubscriptionAddon, Addon

class SubscriptionService:

    @staticmethod
    async def get_subscription(db: AsyncSession, user: User) -> Optional[Subscription]:
        if user.subscription:
            return user.subscription
        # Если связь не загружена, делаем запрос
        result = await db.execute(
            select(Subscription).where(Subscription.user_id == user.id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def can_analyze(db: AsyncSession, user: User) -> tuple[bool, str]:
        """Проверяет, может ли пользователь запустить анализ. Возвращает (разрешено, причина)."""
        sub = await SubscriptionService.get_subscription(db, user)
        if not sub or sub.status != "active":
            return False, "Нет активной подписки"

        now = datetime.now(timezone.utc)

        # Сброс дневного счётчика для гостя
        if sub.plan == PlanEnum.GUEST:
            if (now - sub.last_daily_reset).total_seconds() >= 86400:
                sub.daily_usage = 0
                sub.last_daily_reset = now
                db.add(sub)
                await db.commit()

        # Проверка лимитов по тарифу
        if sub.plan == PlanEnum.GUEST and sub.daily_usage >= 1:
            return False, "Дневной лимит гостя исчерпан"
        elif sub.plan == PlanEnum.FREE and sub.monthly_usage >= 3:
            return False, "Месячный лимит Free исчерпан"
        elif sub.plan == PlanEnum.FREELANCER and sub.monthly_usage >= 15:
            return False, "Месячный лимит Freelancer исчерпан"
        elif sub.plan == PlanEnum.PRO and sub.monthly_usage >= 50:
            return False, "Месячный лимит Pro исчерпан"
        elif sub.plan == PlanEnum.AGENCY and sub.monthly_usage >= 200:
            return False, "Месячный лимит Agency исчерпан"
        # Enterprise – безлимит

        return True, ""

    @staticmethod
    async def has_addon(db: AsyncSession, sub: Subscription, addon_slug: str) -> bool:
        """Проверяет наличие активного аддона у подписки."""
        now = datetime.now(timezone.utc)
        # Загружаем аддоны подписки, если не загружены
        if not sub.addons:
            await db.refresh(sub, ['addons'])
        for sa in sub.addons:
            if sa.is_active and sa.start_date <= now <= sa.end_date:
                # Нужно проверить slug аддона
                await db.refresh(sa, ['addon'])
                if sa.addon.slug == addon_slug and sa.addon.is_active:
                    return True
        return False

    @staticmethod
    async def register_usage(db: AsyncSession, user: User, site_url: str, analyzer_name: str):
        """Увеличивает счётчики и создаёт запись в UsageLog."""
        sub = await SubscriptionService.get_subscription(db, user)
        if sub:
            # Увеличиваем счётчики
            sub.monthly_usage += 1
            if sub.plan == PlanEnum.GUEST:
                sub.daily_usage += 1
            db.add(sub)

        # Создаём запись в лог
        from core.models.usage_log import UsageLog
        log = UsageLog(
            user_id=user.id,
            subscription_id=sub.id if sub else None,
            analyzer_name=analyzer_name,
            site_url=site_url
        )
        db.add(log)
        await db.commit()