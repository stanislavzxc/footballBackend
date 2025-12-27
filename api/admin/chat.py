"""
Управление чатом - админ API
"""
from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from database import get_db, User
from services.chat_service import ChatService
from services.logging_service import LoggingService
from database.models import LogType
from exceptions import ValidationError, ResourceNotFoundError
from logger import api_logger, log_exception
from .auth import verify_admin

router = APIRouter(prefix="/chat", tags=["admin-chat"])


class AdminSendMessageRequest(BaseModel):
    message_text: str


@router.get("/users")
async def get_users_with_messages(
    only_unread: bool = Query(False, description="Показать только пользователей с непрочитанными сообщениями"),
    limit: int = Query(50, ge=1, le=100, description="Количество пользователей"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить список пользователей с сообщениями"""
    api_logger.info(f"Admin {admin.id} getting users with messages, only_unread: {only_unread}")
    
    try:
        chat_service = ChatService(db)
        users = await chat_service.get_users_with_messages(
            limit=limit,
            only_unread=only_unread
        )
        
        api_logger.info(f"Retrieved {len(users)} users with messages")
        
        return {
            "users": users,
            "total": len(users)
        }
        
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting users with messages", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get users with messages"
        )


@router.get("/history/{user_id}")
async def get_user_chat_history(
    user_id: int,
    limit: int = Query(20, ge=1, le=100, description="Количество сообщений"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить историю чата с пользователем (для админа)"""
    api_logger.info(f"Admin {admin.id} getting chat history for user {user_id}")
    
    try:
        chat_service = ChatService(db)
        messages = await chat_service.get_chat_history(
            user_id=user_id,
            limit=limit,
            include_admin_info=True
        )
        
        # Отмечаем сообщения как прочитанные админом
        read_count = await chat_service.mark_messages_as_read(
            user_id=user_id,
            is_admin_reading=True
        )
        
        api_logger.info(f"Retrieved {len(messages)} chat messages for user {user_id}, marked {read_count} as read")
        
        return {
            "messages": messages,
            "total": len(messages),
            "marked_as_read": read_count
        }
        
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting chat history for user {user_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get chat history"
        )


@router.post("/send/{user_id}")
async def send_message_to_user(
    user_id: int,
    request: AdminSendMessageRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Отправить сообщение пользователю от администратора"""
    api_logger.info(f"Admin {admin.id} sending message to user {user_id}")
    
    try:
        # Валидация
        if not request.message_text or not request.message_text.strip():
            raise ValidationError("Message text cannot be empty")
        
        if len(request.message_text.strip()) > 2000:
            raise ValidationError("Message text too long (max 2000 characters)")
        
        # Проверяем, что пользователь существует
        from sqlalchemy import select
        stmt = select(User).where(User.id == user_id)
        result = await db.execute(stmt)
        user = result.scalar_one_or_none()
        
        if not user:
            raise ResourceNotFoundError("User", str(user_id))
        
        # Отправляем сообщение
        chat_service = ChatService(db)
        message = await chat_service.send_message(
            user_id=user_id,
            message_text=request.message_text.strip(),
            admin_id=admin.id,
            is_from_admin=True
        )
        
        if not message:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to send message"
            )
        
        # Логируем отправку сообщения
        try:
            logging_service = LoggingService(db)
            await logging_service.log_event(
                log_type=LogType.ADMIN_ACTION,
                message="Администратор отправил сообщение пользователю в чат",
                user_id=admin.id,
                details=f"Получатель: {user.username or user.full_name} (ID: {user_id}), Длина сообщения: {len(request.message_text)} символов"
            )
        except Exception as log_e:
            api_logger.warning(f"Failed to log admin message: {str(log_e)}")
        
        api_logger.info(f"Admin message sent successfully: {message.id}")
        
        return {
            "success": True,
            "message_id": message.id,
            "timestamp": message.created_at.isoformat(),
            "recipient": {
                "id": user.id,
                "username": user.username,
                "full_name": user.full_name
            }
        }
        
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except ResourceNotFoundError:
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when sending admin message to user {user_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send message"
        )


@router.get("/unread-summary")
async def get_unread_summary(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить сводку по непрочитанным сообщениям"""
    api_logger.info(f"Admin {admin.id} getting unread messages summary")
    
    try:
        chat_service = ChatService(db)
        
        # Получаем пользователей с непрочитанными сообщениями
        users_with_unread = await chat_service.get_users_with_messages(
            limit=100,
            only_unread=True
        )
        
        # Подсчитываем общее количество непрочитанных
        total_unread = sum(user["unread_count"] for user in users_with_unread)
        
        return {
            "total_unread_messages": total_unread,
            "users_with_unread": len(users_with_unread),
            "users": users_with_unread[:10]  # Показываем только первых 10
        }
        
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting unread summary", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get unread summary"
        )


@router.post("/mark-read/{user_id}")
async def mark_user_messages_as_read(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Отметить все сообщения пользователя как прочитанные"""
    api_logger.info(f"Admin {admin.id} marking messages as read for user {user_id}")
    
    try:
        chat_service = ChatService(db)
        count = await chat_service.mark_messages_as_read(
            user_id=user_id,
            is_admin_reading=True
        )
        
        api_logger.info(f"Marked {count} messages as read for user {user_id}")
        
        return {
            "success": True,
            "marked_count": count
        }
        
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when marking messages as read for user {user_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to mark messages as read"
        )