"""
API endpoints for chat functionality
"""
from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, validator

from database import get_db, User
from services.chat_service import ChatService
from services.logging_service import LoggingService
from database.models import LogType
from exceptions import ValidationError
from logger import api_logger, log_exception
from api.security import validate_and_sanitize_input

router = APIRouter(prefix="/chat", tags=["chat"])


class SendMessageRequest(BaseModel):
    message_text: str
    telegram_id: int  # Telegram ID пользователя, с которым ведется чат
    
    @validator('message_text', pre=True)
    def sanitize_message_text(cls, v):
        if not v:
            return v
        return validate_and_sanitize_input(v, "message_text", max_length=2000)


class ChatMessageResponse(BaseModel):
    id: int
    text: str
    isAdmin: bool
    timestamp: str
    sender_name: str = None
    read_by_user: bool
    read_by_admin: bool


@router.post("/send")
async def send_message(
    request: SendMessageRequest,
    db: AsyncSession = Depends(get_db)
):
    """Отправить сообщение в чат (от пользователя)"""
    api_logger.info(f"Sending message from user with telegram_id {request.telegram_id}")
    
    try:
        # Валидация
        if not request.message_text or not request.message_text.strip():
            raise ValidationError("Message text cannot be empty")
        
        if len(request.message_text.strip()) > 2000:
            raise ValidationError("Message text too long (max 2000 characters)")
        
        # Получаем пользователя по telegram_id
        from services.user_service import UserService
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(request.telegram_id)
        
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User with telegram_id {request.telegram_id} not found"
            )
        
        # Отправляем сообщение
        chat_service = ChatService(db)
        message = await chat_service.send_message(
            user_id=user.id,
            message_text=request.message_text.strip(),
            is_from_admin=False
        )
        
        if not message:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to send message"
            )
        
        api_logger.info(f"Message sent successfully: {message.id}")
        
        return {
            "success": True,
            "message_id": message.id,
            "timestamp": message.created_at.isoformat()
        }
        
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when sending message", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send message"
        )


@router.get("/history/{telegram_id}")
async def get_chat_history(
    telegram_id: int,
    limit: int = 7,
    db: AsyncSession = Depends(get_db)
):
    """Получить историю чата пользователя"""
    api_logger.info(f"Getting chat history for telegram_id {telegram_id}")
    
    try:
        if limit < 1 or limit > 50:
            raise ValidationError("Limit must be between 1 and 50")
        
        # Получаем пользователя по telegram_id
        from services.user_service import UserService
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        chat_service = ChatService(db)
        messages = await chat_service.get_chat_history(
            user_id=user.id,
            limit=limit
        )
        
        # Отмечаем сообщения как прочитанные пользователем
        await chat_service.mark_messages_as_read(
            user_id=user.id,
            is_admin_reading=False
        )
        
        api_logger.info(f"Retrieved {len(messages)} chat messages for telegram_id {telegram_id}")
        
        return {
            "messages": messages,
            "total": len(messages)
        }
        
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting chat history for telegram_id {telegram_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get chat history"
        )


@router.get("/unread/{telegram_id}")
async def get_unread_count(
    telegram_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Получить количество непрочитанных сообщений для пользователя"""
    try:
        # Получаем пользователя по telegram_id
        from services.user_service import UserService
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        chat_service = ChatService(db)
        count = await chat_service.get_unread_count(
            user_id=user.id,
            for_admin=False
        )
        
        return {
            "unread_count": count
        }
        
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting unread count for telegram_id {telegram_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get unread count"
        )