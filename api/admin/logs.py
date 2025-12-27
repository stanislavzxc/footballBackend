"""
Управление системными логами - админ API
"""
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db, User
from database.models import LogLevel, LogType
from services.logging_service import LoggingService
from logger import api_logger
from .auth import verify_admin

router = APIRouter(prefix="/logs", tags=["admin-logs"])


@router.get("")
async def get_system_logs(
    limit: int = Query(100, ge=1, le=1000, description="Количество записей"),
    offset: int = Query(0, ge=0, description="Смещение"),
    log_type: Optional[str] = Query(None, description="Тип лога"),
    level: Optional[str] = Query(None, description="Уровень лога"),
    user_id: Optional[int] = Query(None, description="ID пользователя"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить системные логи с фильтрацией"""
    try:
        logging_service = LoggingService(db)
        
        # Преобразуем строковые параметры в enum
        log_type_enum = None
        if log_type:
            try:
                log_type_enum = LogType(log_type)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid log_type: {log_type}"
                )
        
        level_enum = None
        if level:
            try:
                level_enum = LogLevel(level)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid level: {level}"
                )
        
        logs = await logging_service.get_logs(
            limit=limit,
            offset=offset,
            log_type=log_type_enum,
            level=level_enum,
            user_id=user_id
        )
        
        # Форматируем ответ
        formatted_logs = []
        for log in logs:
            formatted_log = {
                "id": log.id,
                "timestamp": log.timestamp.isoformat(),
                "level": log.level,
                "log_type": log.log_type,
                "message": log.message,
                "details": log.details,
                "ip_address": log.ip_address,
                "user": {
                    "id": log.user.id,
                    "username": log.user.username,
                    "full_name": log.user.full_name,
                    "telegram_id": log.user.telegram_id
                } if log.user else None,
                "match": {
                    "id": log.match.id,
                    "date": log.match.date.isoformat(),
                    "start_time": log.match.start_time.isoformat()
                } if log.match else None
            }
            formatted_logs.append(formatted_log)
        
        api_logger.info(f"Retrieved {len(formatted_logs)} system logs")
        
        return {
            "logs": formatted_logs,
            "total": len(formatted_logs),
            "limit": limit,
            "offset": offset
        }
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error retrieving system logs: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve system logs"
        )


@router.get("/types")
async def get_log_types(
    admin: User = Depends(verify_admin)
):
    """Получить доступные типы логов"""
    return {
        "log_types": [log_type.value for log_type in LogType],
        "levels": [level.value for level in LogLevel]
    }


@router.post("/test")
async def create_test_log(
    message: str = Query(..., description="Тестовое сообщение"),
    log_type: str = Query("system", description="Тип лога"),
    level: str = Query("info", description="Уровень лога"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Создать тестовую запись в логе (для отладки)"""
    try:
        logging_service = LoggingService(db)
        
        # Преобразуем параметры
        try:
            log_type_enum = LogType(log_type)
            level_enum = LogLevel(level)
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid parameter: {str(e)}"
            )
        
        log_entry = await logging_service.log_event(
            log_type=log_type_enum,
            message=message,
            level=level_enum,
            user_id=admin.id,
            details="Тестовая запись, созданная администратором"
        )
        
        return {
            "success": True,
            "log_id": log_entry.id,
            "message": "Test log entry created successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error creating test log: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create test log"
        )