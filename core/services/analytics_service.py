"""
Сервис для сбора статистики и построения отчетов.
"""
from datetime import datetime
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from core.models.usage_log import UsageLog
from core.models.user import User

class AnalyticsService:

    @staticmethod
    async def get_user_usage_stats(db: AsyncSession, user: User, days: int = 30) -> dict:
        """Возвращает статистику использования по анализаторам за период."""
        since = datetime.utcnow() - timedelta(days=days)
        result = await db.execute(
            select(UsageLog.analyzer_name, func.count())
            .where(UsageLog.user_id == user.id, UsageLog.timestamp >= since)
            .group_by(UsageLog.analyzer_name)
        )
        stats = {row[0]: row[1] for row in result.all()}
        return stats