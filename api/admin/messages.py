"""
Управление сообщениями - админ API
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from database import get_db, User
from services.notification_service import NotificationService
from services.logging_service import LoggingService
from database.models import LogType
from exceptions import ValidationError, ResourceNotFoundError
from logger import api_logger, log_exception
from .auth import verify_admin

router = APIRouter(prefix="/messages", tags=["admin-messages"])


class SendMessageRequest(BaseModel):
    user_id: int
    message_text: str


@router.post("/send-to-user")
async def send_message_to_user(
    request: SendMessageRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Отправить сообщение пользователю через Telegram бот"""
    api_logger.info(f"Admin {admin.id} sending message to user {request.user_id}")
    
    try:
        # Валидация
        if not request.message_text or not request.message_text.strip():
            raise ValidationError("Message text cannot be empty")
        
        if len(request.message_text.strip()) > 1000:
            raise ValidationError("Message text too long (max 1000 characters)")
        
        # Проверяем, что пользователь существует
        from sqlalchemy import select
        stmt = select(User).where(User.id == request.user_id)
        result = await db.execute(stmt)
        user = result.scalar_one_or_none()
        
        if not user:
            raise ResourceNotFoundError("User", str(request.user_id))
        
        # Формируем сообщение для отправки в бот
        admin_username = admin.username or admin.full_name or f"Админ #{admin.id}"
        
        bot_message = (
            f"💬 Администратор хочет связаться с вами:\n\n"
            f"{request.message_text.strip()}\n\n"
            f"📞 Для связи напишите администратору: @{admin_username}"
        )
        
        # Отправляем уведомление через бота
        notification_service = NotificationService(db)
        success = await notification_service.send_notification(
            user_id=request.user_id,
            message=bot_message,
            notification_type="admin"
        )
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to send message to user"
            )
        
        # Логируем отправку сообщения
        try:
            logging_service = LoggingService(db)
            await logging_service.log_event(
                log_type=LogType.ADMIN_ACTION,
                message="Администратор отправил сообщение пользователю через бот",
                user_id=admin.id,
                details=f"Получатель: {user.username or user.full_name} (ID: {request.user_id}), Длина сообщения: {len(request.message_text)} символов"
            )
        except Exception as log_e:
            api_logger.warning(f"Failed to log admin message: {str(log_e)}")
        
        api_logger.info(f"Admin message sent successfully to user {request.user_id}")
        
        return {
            "success": True,
            "message": "Сообщение отправлено пользователю",
            "recipient": {
                "id": user.id,
                "username": user.username,
                "full_name": user.full_name
            },
            "admin_contact": admin_username
        }
        
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except ResourceNotFoundError:
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when sending admin message to user {request.user_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send message"
        )