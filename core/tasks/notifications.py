"""
Задачи для отправки уведомлений.
"""
async def send_notification(user_id: str, title: str, body: str) -> None:
    # Здесь будет интеграция с email, push и т.п.
    # Пока просто логируем
    import logging
    logging.info(f"Notification to {user_id}: {title}")