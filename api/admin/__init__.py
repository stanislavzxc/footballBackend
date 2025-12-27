"""
Admin API package
Разделенная на модули административная панель
"""
from fastapi import APIRouter

# Создаем главный роутер для админки
admin_router = APIRouter(prefix="/admin")

# Импортируем все подмодули
from .auth import router as auth_router
from .matches import router as matches_router
from .users import router as users_router
from .notifications import router as notifications_router
from .refunds import router as refunds_router
from .questions import router as questions_router
from .venues import router as venues_router
from .stats import router as stats_router
from .logs import router as logs_router
from .chat import router as admin_chat_router
from .messages import router as messages_router
from .excel import router as excel_router

# Подключаем все роутеры
admin_router.include_router(auth_router, prefix="/auth")
admin_router.include_router(matches_router)
admin_router.include_router(users_router)
admin_router.include_router(notifications_router)
admin_router.include_router(refunds_router)
admin_router.include_router(questions_router)
admin_router.include_router(venues_router)
admin_router.include_router(stats_router)
admin_router.include_router(logs_router)
admin_router.include_router(admin_chat_router)
admin_router.include_router(messages_router)
admin_router.include_router(excel_router)

# Экспортируем как router для совместимости
router = admin_router