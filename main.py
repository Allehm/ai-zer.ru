#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Яндекс AI SEO Анализатор — точка входа.
Полностью асинхронный, модульный, готовый к коммерческой эксплуатации.
"""

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

# Загрузка .env до всех остальных импортов
load_dotenv()

from config.settings import settings


class JSONFormatter(logging.Formatter):
    """Форматирует логи в JSON для сбора через Loki/Datadog/docker logs."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0]:
            log_entry["exception"] = self.formatException(record.exc_info)
        if hasattr(record, "request_id"):
            log_entry["request_id"] = record.request_id
        return json.dumps(log_entry, ensure_ascii=False)


# Настройка логирования
log_dir = Path(settings.log_dir)
log_dir.mkdir(exist_ok=True)

root_logger = logging.getLogger()
root_logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))

# JSON-формат для stdout (Docker-совместимый)
json_handler = logging.StreamHandler(sys.stdout)
if settings.log_format == "json":
    json_handler.setFormatter(JSONFormatter())
else:
    json_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
root_logger.addHandler(json_handler)

# Файловый лог (всегда текстовый, для отладки на сервере)
file_handler = logging.FileHandler(log_dir / "app.log", encoding="utf-8")
file_handler.setFormatter(
    logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
)
root_logger.addHandler(file_handler)

logger = logging.getLogger("seo_analyzer")

# Инициализация Sentry при наличии DSN
if settings.sentry_dsn:
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            traces_sample_rate=0.1 if not settings.debug else 1.0,
            environment="production" if not settings.debug else "development",
        )
        logger.info("Sentry инициализирован")
    except ImportError:
        logger.warning("Sentry SDK не установлен")
    except Exception as e:
        logger.warning(f"Ошибка Sentry: {e}")

# Создание приложения через фабрику
from app.factory import create_app

app = create_app(settings)

logger.info(f"Приложение создано. Режим: {'DEBUG' if settings.debug else 'PRODUCTION'}")

# Для совместимости с некоторыми хостингами
application = app

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
    )
