"""
Общие утилиты для API
Устраняет дублирование кода между модулями
"""
from typing import Optional, Callable, Any, Dict, List
from functools import wraps
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from aiogram import Bot
from database import User
from database import Match
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from logger import api_logger, log_exception
from services.notification_service import NotificationService


class BotManager:
    """Менеджер для работы с ботом - устраняет дублирование получения бота"""
    
    _bot_instance = None
    
    @classmethod
    def get_bot(cls) -> Optional[Bot]:
        """Получить экземпляр бота с кешированием"""
        if cls._bot_instance is None:
            try:
                from bot.app import get_bot
                bot_app = get_bot()
                if bot_app and bot_app.bot:
                    cls._bot_instance = bot_app.bot
                else:
                    api_logger.warning("Bot not available")
                    return None
            except Exception as e:
                api_logger.warning(f"Error getting bot instance: {str(e)}")
                return None
        
        return cls._bot_instance
    
    @classmethod
    def reset_bot(cls):
        """Сбросить кешированный экземпляр бота"""
        cls._bot_instance = None


class NotificationManager:
    """Менеджер уведомлений - устраняет дублирование логики отправки"""
    
    def __init__(self, db_session: AsyncSession):
        self.db_session = db_session
        self.notification_service = NotificationService(db_session)
        self.bot = BotManager.get_bot()
    
    async def send_to_users(self, user_ids: List[int], message: str) -> Dict[str, Any]:
        """Отправить уведомление списку пользователей по ID"""
        try:
            if self.bot:
                sent_count = await self.notification_service.send_custom_notification(
                    user_ids=user_ids,
                    message=message,
                    bot=self.bot
                )
            else:
                sent_count = await self.notification_service.send_custom_notification(
                    user_ids=user_ids,
                    message=message
                )
            
            return {
                "success": sent_count > 0,
                "sent_count": sent_count,
                "total_count": len(user_ids)
            }
        except Exception as e:
            api_logger.error(f"Error sending notifications: {str(e)}")
            return {
                "success": False,
                "sent_count": 0,
                "total_count": len(user_ids),
                "error": str(e)
            }
    
    async def broadcast_to_all(self, message: str) -> Dict[str, Any]:
        """Отправить уведомление всем пользователям"""
        try:
            if self.bot:
                results = await self.notification_service.send_notification_to_all(message, self.bot)
            else:
                results = await self.notification_service.send_notification_to_all(message, None)
            
            sent_count = sum(1 for r in results if r["success"])
            
            return {
                "success": sent_count > 0,
                "sent_count": sent_count,
                "total_count": len(results)
            }
        except Exception as e:
            api_logger.error(f"Error broadcasting notification: {str(e)}")
            return {
                "success": False,
                "sent_count": 0,
                "total_count": 0,
                "error": str(e)
            }
    
    async def broadcast_to_admins(self, message: str) -> Dict[str, Any]:
        """Отправить уведомление всем админам"""
        try:
            if self.bot:
                results = await self.notification_service.send_notification_to_admins(message, self.bot)
            else:
                results = await self.notification_service.send_notification_to_admins(message, None)
            
            sent_count = sum(1 for r in results if r["success"])
            
            return {
                "success": sent_count > 0,
                "sent_count": sent_count,
                "total_count": len(results)
            }
        except Exception as e:
            api_logger.error(f"Error broadcasting to admins: {str(e)}")
            return {
                "success": False,
                "sent_count": 0,
                "total_count": 0,
                "error": str(e)
            }


def handle_api_errors(func: Callable) -> Callable:
    """
    Декоратор для унифицированной обработки ошибок API
    Устраняет дублирование try/except блоков
    """
    @wraps(func)
    async def wrapper(*args, **kwargs):
        try:
            return await func(*args, **kwargs)
        except HTTPException:
            # Пропускаем HTTP исключения дальше
            raise
        except Exception as e:
            # Логируем и преобразуем в HTTP исключение
            log_exception(api_logger, f"Error in {func.__name__}", e)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Internal server error: {str(e)}"
            )
    
    return wrapper


def validate_user_exists(db_session: AsyncSession):
    """
    Декоратор для проверки существования пользователя
    Устраняет дублирование проверок пользователей
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Ищем user_id в аргументах
            user_id = None
            if 'user_id' in kwargs:
                user_id = kwargs['user_id']
            elif len(args) > 0 and isinstance(args[0], int):
                user_id = args[0]
            
            if user_id:
                
                stmt = select(User).where(User.id == user_id)
                result = await db_session.execute(stmt)
                user = result.scalar_one_or_none()
                
                if not user:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"User with ID {user_id} not found"
                    )
            
            return await func(*args, **kwargs)
        
        return wrapper
    return decorator


class APIResponse:
    """Стандартизированные ответы API"""
    
    @staticmethod
    def success(message: str = "Operation completed successfully", data: Any = None) -> Dict[str, Any]:
        """Успешный ответ"""
        response = {"success": True, "message": message}
        if data is not None:
            response["data"] = data
        return response
    
    @staticmethod
    def error(message: str = "Operation failed", error_code: Optional[str] = None) -> Dict[str, Any]:
        """Ответ с ошибкой"""
        response = {"success": False, "message": message}
        if error_code:
            response["error_code"] = error_code
        return response
    
    @staticmethod
    def notification_result(sent_count: int, total_count: int, message: str = "") -> Dict[str, Any]:
        """Результат отправки уведомлений"""
        return {
            "success": sent_count > 0,
            "sent_count": sent_count,
            "total_count": total_count,
            "message": message or f"Sent to {sent_count}/{total_count} users"
        }


class DatabaseManager:
    """Менеджер для работы с базой данных - устраняет дублирование запросов"""
    
    @staticmethod
    async def get_user_by_id(db: AsyncSession, user_id: int):
        """Получить пользователя по ID"""
        
        stmt = select(User).where(User.id == user_id)
        result = await db.execute(stmt)
        return result.scalar_one_or_none()
    
    @staticmethod
    async def get_users_by_ids(db: AsyncSession, user_ids: List[int]):
        """Получить пользователей по списку ID"""
        
        
        stmt = select(User).where(User.id.in_(user_ids))
        result = await db.execute(stmt)
        return result.scalars().all()
    
    @staticmethod
    async def get_match_by_id(db: AsyncSession, match_id: int):
        """Получить матч по ID"""
        
        
        
        stmt = (
            select(Match)
            .options(selectinload(Match.venue))
            .where(Match.id == match_id)
        )
        result = await db.execute(stmt)
        return result.scalar_one_or_none()


# Константы для уменьшения дублирования
class APIConstants:
    """Константы API"""
    
    # HTTP статусы
    HTTP_200_OK = status.HTTP_200_OK
    HTTP_201_CREATED = status.HTTP_201_CREATED
    HTTP_204_NO_CONTENT = status.HTTP_204_NO_CONTENT
    HTTP_400_BAD_REQUEST = status.HTTP_400_BAD_REQUEST
    HTTP_401_UNAUTHORIZED = status.HTTP_401_UNAUTHORIZED
    HTTP_403_FORBIDDEN = status.HTTP_403_FORBIDDEN
    HTTP_404_NOT_FOUND = status.HTTP_404_NOT_FOUND
    HTTP_500_INTERNAL_SERVER_ERROR = status.HTTP_500_INTERNAL_SERVER_ERROR
    
    # Сообщения
    USER_NOT_FOUND = "User not found"
    MATCH_NOT_FOUND = "Match not found"
    VENUE_NOT_FOUND = "Venue not found"
    REGISTRATION_NOT_FOUND = "Registration not found"
    UNAUTHORIZED_ACCESS = "Unauthorized access"
    INTERNAL_SERVER_ERROR = "Internal server error"
    
    # Лимиты
    DEFAULT_PAGE_SIZE = 100
    MAX_PAGE_SIZE = 1000
    DEFAULT_NOTIFICATION_LIMIT = 1000