"""
Система уведомлений - админ API
Оптимизированная версия с использованием общих утилит
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from database import get_db, User
from logger import api_logger
from api.schemas import NotificationRequest, NotificationResponse, ErrorResponse
from api.common import (
    NotificationManager, 
    handle_api_errors, 
    APIResponse, 
    DatabaseManager,
    APIConstants
)
from .auth import verify_admin

router = APIRouter(prefix="/notifications", tags=["admin-notifications"])


@router.post("/send", response_model=NotificationResponse)
@handle_api_errors
async def send_custom_notification(
    notification_data: NotificationRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Отправить пользовательское уведомление указанным пользователям"""
    api_logger.info(f"Admin {admin.id} sending notification to {len(notification_data.user_ids)} users")
    
    # Проверяем существование пользователей
    existing_users = await DatabaseManager.get_users_by_ids(db, notification_data.user_ids)
    existing_user_ids = [user.id for user in existing_users]
    
    if not existing_user_ids:
        raise HTTPException(
            status_code=APIConstants.HTTP_400_BAD_REQUEST,
            detail="No valid users found"
        )
    
    # Отправляем уведомления через менеджер
    notification_manager = NotificationManager(db)
    result = await notification_manager.send_to_users(existing_user_ids, notification_data.message)
    
    api_logger.info(f"Sent notification to {result['sent_count']}/{result['total_count']} users")
    
    return NotificationResponse(
        success=result["success"],
        sent_count=result["sent_count"],
        total_count=result["total_count"]
    )


@router.post("/broadcast", response_model=NotificationResponse)
@handle_api_errors
async def broadcast_notification(
    message: str,
    to_admins_only: bool = False,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Отправить уведомление всем пользователям или только админам"""
    api_logger.info(f"Admin {admin.id} broadcasting notification (admins_only: {to_admins_only})")
    
    notification_manager = NotificationManager(db)
    
    if to_admins_only:
        result = await notification_manager.broadcast_to_admins(message)
    else:
        result = await notification_manager.broadcast_to_all(message)
    
    api_logger.info(f"Broadcast sent to {result['sent_count']}/{result['total_count']} users")
    
    return NotificationResponse(
        success=result["success"],
        sent_count=result["sent_count"],
        total_count=result["total_count"]
    )


@router.post("/test/{user_id}")
@handle_api_errors
async def send_test_notification(
    user_id: int,
    message: str = "🧪 Тестовое уведомление от администратора",
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Отправить тестовое уведомление конкретному пользователю"""
    api_logger.info(f"Admin {admin.id} sending test notification to user {user_id}")
    
    # Проверяем существование пользователя
    user = await DatabaseManager.get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=APIConstants.HTTP_404_NOT_FOUND,
            detail=APIConstants.USER_NOT_FOUND
        )
    
    # Отправляем тестовое уведомление
    notification_manager = NotificationManager(db)
    result = await notification_manager.send_to_users([user_id], message)
    
    return {
        "success": result["success"],
        "user_id": user_id,
        "message": message,
        "telegram_id": user.telegram_id,
        "sent": result["sent_count"] > 0
    }