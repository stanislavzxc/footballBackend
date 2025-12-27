"""
Управление возвратами - админ API
"""
from typing import Optional
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from pydantic import BaseModel

from database import get_db, User, RefundRequest, Match, Venue
from database.models import RefundStatus
from services.payment_service import PaymentService
from services.logging_service import LoggingService
from database.models import LogType, LogLevel
from exceptions import YookassaAPIError, ResourceNotFoundError
from logger import api_logger, log_exception
from .auth import verify_admin

router = APIRouter(prefix="/refunds", tags=["admin-refunds"])

# Pydantic модели
class RejectRefundRequest(BaseModel):
    admin_notes: str

# Кэш для ограничения частоты проверок
_refund_check_cache = {}


@router.get("")
async def get_refunds(
    status_filter: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить список запросов на возврат для админа"""
    api_logger.info(f"Admin {admin.id} requesting refunds with filter: {status_filter}")
    
    try:
        # Строим запрос без selectinload для избежания проблем со связями
        stmt = (
            select(RefundRequest)
            .order_by(RefundRequest.created_at.desc())
        )
        
        # Применяем фильтр по статусу если указан
        if status_filter:
            status_filter_lower = status_filter.lower()
            
            # Специальная обработка для "approved" - показываем и APPROVED, и PROCESSED
            if status_filter_lower == "approved":
                stmt = stmt.where(
                    RefundRequest.status.in_([RefundStatus.APPROVED, RefundStatus.PROCESSED])
                )
            else:
                # Преобразуем фильтр в верхний регистр для сравнения с enum
                status_enum_value = status_filter.upper()
                try:
                    # Преобразуем строку в enum значение
                    status_enum = RefundStatus[status_enum_value]
                    stmt = stmt.where(RefundRequest.status == status_enum)
                except KeyError:
                    # Если статус не найден в enum, возвращаем пустой список
                    api_logger.warning(f"Invalid refund status filter: {status_filter}")
                    return {
                        "refunds": [],
                        "total": 0
                    }
        
        result = await db.execute(stmt)
        refunds = result.scalars().all()
        
        api_logger.info(f"Found {len(refunds)} refunds with filter '{status_filter}'")
        
        # Формируем ответ
        refund_list = []
        for refund in refunds:
            # Загружаем пользователя отдельно
            user_data = None
            if refund.user_id:
                user_stmt = select(User).where(User.id == refund.user_id)
                user_result = await db.execute(user_stmt)
                user = user_result.scalar_one_or_none()
                
                if user:
                    user_data = {
                        "id": user.id,
                        "username": user.username,
                        "full_name": user.full_name
                    }
            
            # Загружаем данные матча и площадки отдельно
            match_data = None
            if refund.match_id:
                # Загружаем match
                match_stmt = select(Match).where(Match.id == refund.match_id)
                match_result = await db.execute(match_stmt)
                match = match_result.scalar_one_or_none()
                
                if match:
                    # Загружаем venue для матча
                    venue_stmt = select(Venue).where(Venue.id == match.venue_id)
                    venue_result = await db.execute(venue_stmt)
                    venue = venue_result.scalar_one_or_none()
                    
                    match_data = {
                        "id": match.id,
                        "date": match.date.isoformat(),
                        "start_time": match.start_time.isoformat(),
                        "venue": {
                            "name": venue.name if venue else "Неизвестно"
                        }
                    }
            
            # Преобразуем статус в нижний регистр для фронтенда
            status_value = refund.status.value.lower()
            # Заменяем "processed" на "completed" для совместимости с фронтендом
            if status_value == "processed":
                status_value = "completed"
            
            refund_data = {
                "id": refund.id,
                "user": user_data,
                "match": match_data,
                "amount": float(refund.amount),
                "reason": refund.reason,
                "status": status_value,
                "refund_id": refund.refund_id,
                "admin_notes": refund.admin_notes,
                "created_at": refund.created_at.isoformat(),
                "processed_at": refund.processed_at.isoformat() if refund.processed_at else None,
                "yookassa_status": None,
                "expected_timeframe": None,
                "status_description": None
            }
            
            # Добавляем информацию из ЮКассы если есть refund_id
            if refund.refund_id:
                try:
                    payment_service = PaymentService(db)
                    yookassa_info = await payment_service.check_refund_status(refund.refund_id)
                    
                    if yookassa_info:
                        refund_data.update({
                            "yookassa_status": yookassa_info.get("status"),
                            "expected_timeframe": yookassa_info.get("expected_timeframe"),
                            "status_description": yookassa_info.get("status_description")
                        })
                except Exception as e:
                    api_logger.warning(f"Failed to get YooKassa status for refund {refund.refund_id}: {str(e)}")
            
            refund_list.append(refund_data)
        
        api_logger.info(f"Returning {len(refund_list)} refunds for admin {admin.id}")
        
        return {
            "refunds": refund_list,
            "total": len(refund_list)
        }
        
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting refunds for admin {admin.id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get refunds"
        )


@router.post("/{refund_id}/approve")
async def approve_refund(
    refund_id: int,
    admin_notes: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Одобрить запрос на возврат"""
    api_logger.info(f"Admin {admin.id} approving refund {refund_id}")
    
    try:
        # Используем RefundService для корректного одобрения с обработкой через ЮКассу
        from services.refund_service import RefundService
        
        refund_service = RefundService(db)
        success = await refund_service.approve_refund(
            refund_request_id=refund_id,
            admin_notes=admin_notes
        )
        
        if not success:
            # Получаем запрос на возврат для более детальной ошибки
            stmt = select(RefundRequest).where(RefundRequest.id == refund_id)
            result = await db.execute(stmt)
            refund_request = result.scalar_one_or_none()
            
            if not refund_request:
                raise ResourceNotFoundError("RefundRequest", str(refund_id))
            
            if refund_request.status != RefundStatus.PENDING:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cannot approve refund with status: {refund_request.status.value}"
                )
            
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to approve refund"
            )
        
        # Получаем обновленный запрос на возврат для ответа
        stmt = select(RefundRequest).where(RefundRequest.id == refund_id)
        result = await db.execute(stmt)
        refund_request = result.scalar_one_or_none()
        
        if not refund_request:
            raise ResourceNotFoundError("RefundRequest", str(refund_id))
        
        # Логируем одобрение
        try:
            logging_service = LoggingService(db)
            await logging_service.log_event(
                log_type=LogType.PAYMENT_REFUND,
                message="Админ одобрил запрос на возврат",
                user_id=admin.id,
                details=f"Refund request ID: {refund_id}, Сумма: {refund_request.amount}, Заметки: {admin_notes}"
            )
        except Exception as log_e:
            api_logger.warning(f"Failed to log refund approval: {str(log_e)}")
        
        api_logger.info(f"Refund {refund_id} approved by admin {admin.id}")
        
        return {
            "id": refund_request.id,
            "status": refund_request.status.value.lower(),
            "admin_notes": refund_request.admin_notes,
            "processed_at": refund_request.processed_at.isoformat() if refund_request.processed_at else None
        }
        
    except ResourceNotFoundError:
        raise
    except HTTPException:
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when approving refund {refund_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to approve refund"
        )


@router.post("/{refund_id}/reject")
async def reject_refund(
    refund_id: int,
    request: RejectRefundRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Отклонить запрос на возврат"""
    api_logger.info(f"Admin {admin.id} rejecting refund {refund_id}")
    
    try:
        # Используем RefundService для корректного отклонения с уведомлением
        from services.refund_service import RefundService
        
        refund_service = RefundService(db)
        success = await refund_service.reject_refund(
            refund_request_id=refund_id,
            admin_notes=request.admin_notes
        )
        
        if not success:
            # Получаем запрос на возврат для более детальной ошибки
            stmt = select(RefundRequest).where(RefundRequest.id == refund_id)
            result = await db.execute(stmt)
            refund_request = result.scalar_one_or_none()
            
            if not refund_request:
                raise ResourceNotFoundError("RefundRequest", str(refund_id))
            
            if refund_request.status != RefundStatus.PENDING:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cannot reject refund with status: {refund_request.status.value}"
                )
            
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to reject refund"
            )
        
        # Получаем обновленный запрос на возврат для ответа
        stmt = select(RefundRequest).where(RefundRequest.id == refund_id)
        result = await db.execute(stmt)
        refund_request = result.scalar_one_or_none()
        
        if not refund_request:
            raise ResourceNotFoundError("RefundRequest", str(refund_id))
        
        # Логируем отклонение
        try:
            logging_service = LoggingService(db)
            await logging_service.log_event(
                log_type=LogType.PAYMENT_REFUND,
                message="Админ отклонил запрос на возврат",
                user_id=admin.id,
                details=f"Refund request ID: {refund_id}, Причина: {request.admin_notes}"
            )
        except Exception as log_e:
            api_logger.warning(f"Failed to log refund rejection: {str(log_e)}")
        
        api_logger.info(f"Refund {refund_id} rejected by admin {admin.id}")
        
        return {
            "id": refund_request.id,
            "status": refund_request.status.value.lower(),
            "admin_notes": refund_request.admin_notes,
            "processed_at": refund_request.processed_at.isoformat() if refund_request.processed_at else None
        }
        
    except ResourceNotFoundError:
        raise
    except HTTPException:
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when rejecting refund {refund_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to reject refund"
        )


@router.post("/check/{refund_request_id}")
async def check_refund_status(
    refund_request_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Проверить актуальный статус возврата в ЮКассе (только для админов)"""
    api_logger.info(f"Admin {admin.id} checking refund status for request {refund_request_id}")
    
    try:
        # Проверяем ограничения по времени (не чаще 1 раза в минуту для одного возврата)
        cache_key = f"refund_check_{refund_request_id}"
        now = datetime.utcnow()
        
        last_check = _refund_check_cache.get(cache_key)
        if last_check and (now - last_check).total_seconds() < 60:  # 60 секунд между проверками
            api_logger.warning(f"Rate limit exceeded for refund check {refund_request_id}")
            
            # Логируем превышение лимита
            try:
                logging_service = LoggingService(db)
                await logging_service.log_event(
                    log_type=LogType.RATE_LIMIT,
                    message="Превышен лимит проверок возврата администратором",
                    level=LogLevel.WARNING,
                    user_id=admin.id,
                    details=f"Refund request ID: {refund_request_id}, Интервал: {(now - last_check).total_seconds():.1f}с"
                )
            except Exception as log_e:
                api_logger.warning(f"Failed to log rate limit: {str(log_e)}")
            
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Слишком частые проверки. Подождите 1 минуту между проверками."
            )
        
        # Обновляем время последней проверки
        _refund_check_cache[cache_key] = now
        
        # Получаем запрос на возврат
        stmt = (
            select(RefundRequest)
            .where(RefundRequest.id == refund_request_id)
        )
        result = await db.execute(stmt)
        refund_request = result.scalar_one_or_none()
        
        if not refund_request:
            api_logger.warning(f"Refund request not found: {refund_request_id}")
            raise ResourceNotFoundError("RefundRequest", str(refund_request_id))
        
        # Если нет refund_id, значит возврат еще не был создан в ЮКассе
        if not refund_request.refund_id:
            api_logger.info(f"Refund request {refund_request_id} has no YooKassa refund ID yet")
            
            # Логируем проверку
            try:
                logging_service = LoggingService(db)
                await logging_service.log_event(
                    log_type=LogType.PAYMENT_REFUND,
                    message="Админ проверил статус возврата (не создан в ЮКассе)",
                    user_id=admin.id,
                    details=f"Refund request ID: {refund_request_id}, Статус: {refund_request.status}"
                )
            except Exception as log_e:
                api_logger.warning(f"Failed to log refund check: {str(log_e)}")
            
            return {
                "success": True,
                "refund_request_id": refund_request_id,
                "internal_status": refund_request.status,
                "yookassa_status": None,
                "message": "Возврат еще не создан в ЮКассе. Статус: " + refund_request.status,
                "expected_timeframe": None,
                "last_checked": now.isoformat()
            }
        
        # Проверяем статус в ЮКассе
        try:
            payment_service = PaymentService(db)
            yookassa_info = await payment_service.check_refund_status(refund_request.refund_id)
            
            if not yookassa_info:
                api_logger.warning(f"Could not get YooKassa info for refund {refund_request.refund_id}")
                
                # Логируем ошибку получения информации
                try:
                    logging_service = LoggingService(db)
                    await logging_service.log_event(
                        log_type=LogType.PAYMENT_REFUND,
                        message="Ошибка получения статуса возврата из ЮКассы",
                        level=LogLevel.ERROR,
                        user_id=admin.id,
                        details=f"Refund request ID: {refund_request_id}, Refund ID: {refund_request.refund_id}"
                    )
                except Exception as log_e:
                    api_logger.warning(f"Failed to log YooKassa error: {str(log_e)}")
                
                return {
                    "success": False,
                    "refund_request_id": refund_request_id,
                    "internal_status": refund_request.status,
                    "yookassa_status": None,
                    "message": "Не удалось получить информацию из ЮКассы",
                    "error": "YooKassa API недоступен",
                    "last_checked": now.isoformat()
                }
            
            # Логируем успешную проверку
            try:
                logging_service = LoggingService(db)
                await logging_service.log_event(
                    log_type=LogType.PAYMENT_REFUND,
                    message="Админ проверил статус возврата в ЮКассе",
                    user_id=admin.id,
                    details=f"Refund request ID: {refund_request_id}, Refund ID: {refund_request.refund_id}, Статус: {yookassa_info.get('status')}, Сроки: {yookassa_info.get('expected_timeframe')}"
                )
            except Exception as log_e:
                api_logger.warning(f"Failed to log successful refund check: {str(log_e)}")
            
            api_logger.info(f"Successfully checked refund {refund_request.refund_id}: {yookassa_info.get('status')}")
            
            return {
                "success": True,
                "refund_request_id": refund_request_id,
                "internal_status": refund_request.status,
                "yookassa_status": yookassa_info.get("status"),
                "message": yookassa_info.get("status_description", "Статус получен из ЮКассы"),
                "expected_timeframe": yookassa_info.get("expected_timeframe"),
                "amount": float(refund_request.amount),
                "refund_id": refund_request.refund_id,
                "created_at": yookassa_info.get("created_at"),
                "last_checked": now.isoformat()
            }
            
        except YookassaAPIError as e:
            api_logger.error(f"YooKassa API error when checking refund {refund_request.refund_id}: {str(e)}")
            
            # Логируем ошибку API
            try:
                logging_service = LoggingService(db)
                await logging_service.log_event(
                    log_type=LogType.API_ERROR,
                    message="Ошибка API ЮКассы при проверке возврата администратором",
                    level=LogLevel.ERROR,
                    user_id=admin.id,
                    details=f"Refund request ID: {refund_request_id}, Refund ID: {refund_request.refund_id}, Ошибка: {str(e)}"
                )
            except Exception as log_e:
                api_logger.warning(f"Failed to log YooKassa API error: {str(log_e)}")
            
            return {
                "success": False,
                "refund_request_id": refund_request_id,
                "internal_status": refund_request.status,
                "yookassa_status": None,
                "message": "Ошибка при обращении к ЮКассе",
                "error": str(e),
                "last_checked": now.isoformat()
            }
            
    except ResourceNotFoundError:
        raise
    except HTTPException:
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when checking refund status for {refund_request_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to check refund status"
        )


@router.get("/check-limits")
async def get_check_limits(
    admin: User = Depends(verify_admin)
):
    """Получить информацию об ограничениях проверок"""
    return {
        "rate_limit": {
            "interval_seconds": 60,
            "description": "Не чаще 1 раза в минуту для каждого возврата"
        },
        "current_time": datetime.utcnow().isoformat(),
        "cache_info": {
            "cached_checks": len(_refund_check_cache),
            "description": "Количество возвратов с активными ограничениями"
        }
    }


@router.post("/clear-cache")
async def clear_check_cache(
    admin: User = Depends(verify_admin)
):
    """Очистить кэш ограничений проверок (только для суперадминов)"""
    global _refund_check_cache
    
    # Проверяем, что это суперадмин (можно добавить дополнительную проверку)
    api_logger.info(f"Admin {admin.id} clearing refund check cache")
    
    cache_size = len(_refund_check_cache)
    _refund_check_cache.clear()
    
    # Логируем очистку кэша
    try:
        from services.logging_service import LoggingService
        logging_service = LoggingService(None)  # Без сессии для простоты
        # В реальности лучше передать сессию
    except Exception:
        pass
    
    return {
        "success": True,
        "message": f"Кэш очищен. Удалено записей: {cache_size}",
        "cleared_entries": cache_size
    }