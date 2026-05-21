"""
Настройки и точка входа для arq-воркера.
"""
from arq import create_pool
from arq.connections import RedisSettings
from config.settings import settings

async def startup(ctx):
    # Здесь можно подгрузить реестр анализаторов, БД и т.п.
    pass

async def shutdown(ctx):
    pass

# Настройки Redis
redis_settings = RedisSettings(
    host=settings.redis_url.host,
    port=settings.redis_url.port,
    password=settings.redis_password or None,
    database=0,
)

# Этот словарь будет использоваться воркером
FUNCTIONS = [
    "core.tasks.analysis.mass_analysis",
    "core.tasks.notifications.send_notification",
]