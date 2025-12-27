"""
Payment API endpoints for ЮКасса integration (без вебхуков)
Все проверки статусов происходят через polling API
"""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from database import get_db, Registration
from services.payment_service import PaymentService
from services.notification_service import NotificationService
from services.logging_service import LoggingService
from database.models import LogType, LogLevel
from exceptions import (
    PaymentError, 
    ResourceNotFoundError, 
    ValidationError, 
    YookassaAPIError
)
from logger import api_logger, log_exception
from api.schemas import (
    PaymentCreateRequest,
    PaymentCreateResponse,
    PaymentCheckResponse,
    ErrorResponse
)
from api.common import BotManager

router = APIRouter(prefix="/payments", tags=["payments"])


@router.get("/check/{payment_id}")
async def check_payment_status_manual(
    payment_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Manually check payment status (for debugging)"""
    try:
        payment_service = PaymentService(db)
        status = await payment_service.check_payment_status(payment_id)
        
        return {
            "payment_id": payment_id,
            "status": status,
            "checked_at": datetime.utcnow().isoformat()
        }
    except Exception as e:
        api_logger.error(f"Error checking payment {payment_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/registration/{registration_id}/status")
async def check_registration_payment_status(
    registration_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Check registration and its payment status (for debugging)"""
    try:
        from sqlalchemy import select
        from database import Registration
        
        stmt = select(Registration).where(Registration.id == registration_id)
        result = await db.execute(stmt)
        registration = result.scalar_one_or_none()
        
        if not registration:
            raise HTTPException(status_code=404, detail="Registration not found")
        
        response = {
            "registration_id": registration.id,
            "payment_status": registration.payment_status.value if registration.payment_status else None,
            "payment_id": registration.payment_id,
            "registered_at": registration.registered_at.isoformat(),
            "type": registration.type.value
        }
        
        # Если есть payment_id, проверяем статус в ЮКассе
        if registration.payment_id:
            payment_service = PaymentService(db)
            yookassa_status = await payment_service.check_payment_status(registration.payment_id)
            response["yookassa_status"] = yookassa_status
        
        return response
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error checking registration {registration_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/create", response_model=PaymentCreateResponse, responses={
    400: {"model": ErrorResponse, "description": "Bad Request"},
    404: {"model": ErrorResponse, "description": "Registration not found"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"}
})
async def create_payment(
    payment_data: PaymentCreateRequest,
    db: AsyncSession = Depends(get_db)
):
    """Create payment for registration"""
    api_logger.info(f"Creating payment for registration {payment_data.registration_id}")
    
    try:
        # Validate input
        if payment_data.amount <= 0:
            api_logger.warning(f"Invalid amount: {payment_data.amount}")
            raise ValidationError("Amount must be greater than zero")
        
        if not payment_data.return_url:
            api_logger.warning("Return URL is required")
            raise ValidationError("Return URL is required")
        
        payment_service = PaymentService(db)
        
        try:
            # Verify registration exists and is eligible for payment
            registration = await db.get(Registration, payment_data.registration_id)
            if not registration:
                api_logger.warning(f"Registration not found: {payment_data.registration_id}")
                raise ResourceNotFoundError("Registration", str(payment_data.registration_id))
            
            # Create payment
            payment_result = await payment_service.create_payment(
                registration_id=payment_data.registration_id,
                amount=payment_data.amount,
                description=payment_data.description or f"Payment for match registration #{payment_data.registration_id}",
                return_url=payment_data.return_url
            )
            
            # Log payment creation in admin logs
            try:
                logging_service = LoggingService(db)
                await logging_service.log_payment_event(
                    user_id=registration.user_id,
                    match_id=registration.match_id,
                    event="Создание платежа через API",
                    details=f"Сумма: {payment_data.amount}₽, Payment ID: {payment_result['payment_id']}, URL: {payment_result['confirmation_url']}"
                )
            except Exception as e:
                api_logger.warning(f"Failed to log payment creation: {str(e)}")
            
            # Фоновый мониторинг отключен - пользователь сам проверяет оплату
            api_logger.info(f"Payment created without automatic monitoring for registration {payment_data.registration_id}")
            
            api_logger.info(f"Payment created: {payment_result['payment_id']} for registration {payment_data.registration_id}")
            
            return PaymentCreateResponse(
                success=True,
                payment_id=payment_result["payment_id"],
                confirmation_url=payment_result["confirmation_url"],
                status=payment_result["status"]
            )
            
        except SQLAlchemyError as e:
            log_exception(api_logger, f"Database error when creating payment for registration {payment_data.registration_id}", e)
            raise PaymentError(f"Database error: {str(e)}")
            
    except ResourceNotFoundError as e:
        # Let the middleware handle this
        raise
    except ValidationError as e:
        # Let the middleware handle this
        raise
    except PaymentError as e:
        # Let the middleware handle this
        raise
    except YookassaAPIError as e:
        # Let the middleware handle this
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when creating payment for registration {payment_data.registration_id}", e)
        raise PaymentError(f"Failed to create payment: {str(e)}")








@router.post("/check/{registration_id}", response_model=PaymentCheckResponse, responses={
    400: {"model": ErrorResponse, "description": "Bad Request"},
    404: {"model": ErrorResponse, "description": "Registration not found"},
    429: {"model": ErrorResponse, "description": "Too many requests"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"}
})
async def check_payment_status(
    registration_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Check payment status for registration with rate limiting"""
    api_logger.info(f"Checking payment status for registration {registration_id}")
    
    try:
        if registration_id <= 0:
            api_logger.warning(f"Invalid registration ID: {registration_id}")
            raise ValidationError("Registration ID must be positive")
        
        # Проверяем ограничения по времени (кэш последних проверок)
        from datetime import datetime, timedelta
        import json
        
        cache_key = f"payment_check_{registration_id}"
        
        # Простая проверка в памяти (в продакшене лучше использовать Redis)
        if not hasattr(check_payment_status, '_cache'):
            check_payment_status._cache = {}
        
        now = datetime.utcnow()
        last_check = check_payment_status._cache.get(cache_key)
        
        if last_check and (now - last_check).total_seconds() < 30:  # 30 секунд между проверками
            api_logger.warning(f"Rate limit exceeded for registration {registration_id}")
            
            # Log rate limit exceeded
            try:
                logging_service = LoggingService(db)
                await logging_service.log_event(
                    log_type=LogType.SYSTEM,
                    message="Превышен лимит проверок платежа",
                    level=LogLevel.WARNING,
                    details=f"Registration ID: {registration_id}, Интервал: {(now - last_check).total_seconds():.1f}с"
                )
            except Exception as e:
                api_logger.warning(f"Failed to log rate limit: {str(e)}")
            
            raise ValidationError("Слишком частые проверки. Подождите 30 секунд.")
        
        # Обновляем время последней проверки
        check_payment_status._cache[cache_key] = now
        
        # Получаем регистрацию
        stmt = select(Registration).where(Registration.id == registration_id)
        result = await db.execute(stmt)
        registration = result.scalar_one_or_none()
        
        if not registration:
            api_logger.warning(f"Registration not found: {registration_id}")
            raise ResourceNotFoundError("Registration", str(registration_id))
        
        if not registration.payment_id:
            api_logger.warning(f"No payment ID for registration {registration_id}")
            return {
                "success": False,
                "status": "no_payment",
                "message": "Платеж не найден"
            }
        
        payment_service = PaymentService(db)
        
        try:
            # Проверяем и обновляем статус платежа
            result = await payment_service.check_and_update_payment_status(registration.id)
            
            # Log payment status check
            try:
                logging_service = LoggingService(db)
                await logging_service.log_payment_event(
                    user_id=registration.user_id,
                    match_id=registration.match_id,
                    event="Проверка статуса платежа",
                    details=f"Payment ID: {registration.payment_id}, Статус: {result['status'] if result else 'error'}, Обновлен: {'да' if result and result.get('updated') else 'нет'}"
                )
            except Exception as e:
                api_logger.warning(f"Failed to log payment check: {str(e)}")
            
            if not result:
                api_logger.warning(f"Failed to check payment status for registration {registration_id}")
                return {
                    "success": False,
                    "status": "error",
                    "message": "Ошибка при проверке платежа"
                }
            
            # Отправляем уведомления если статус обновился
            if result.get("updated"):
                try:
                    from services.notification_service import NotificationService
                    from api.common import BotManager
                    
                    notification_service = NotificationService(db)
                    bot = BotManager.get_bot()
                    
                    if result["status"] == "paid":
                        await notification_service.send_payment_confirmation(registration.id, bot)
                    elif result["status"] == "failed":
                        await notification_service.send_moved_to_reserve_notification(
                            registration.id, "payment_failed", bot
                        )
                except Exception as e:
                    api_logger.warning(f"Failed to send notification: {str(e)}")
            
            return {
                "success": result["status"] in ["paid"],
                "status": result["status"],
                "message": result["message"]
            }
            
        except YookassaAPIError as e:
            api_logger.error(f"Yookassa API error: {str(e)}")
            
            # Log Yookassa API error
            try:
                logging_service = LoggingService(db)
                await logging_service.log_payment_event(
                    user_id=registration.user_id,
                    match_id=registration.match_id,
                    event="Ошибка API ЮКассы при проверке",
                    details=f"Payment ID: {registration.payment_id}, Ошибка: {str(e)}",
                    level=LogLevel.ERROR
                )
            except Exception as log_e:
                api_logger.warning(f"Failed to log Yookassa error: {str(log_e)}")
            
            return {
                "success": False,
                "status": "api_error",
                "message": "Ошибка при проверке платежа. Попробуйте позже."
            }
            
    except ResourceNotFoundError as e:
        raise
    except ValidationError as e:
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when checking payment for registration {registration_id}", e)
        raise PaymentError(f"Failed to check payment status: {str(e)}")


@router.get("/status/{payment_id}", responses={
    404: {"model": ErrorResponse, "description": "Payment not found"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"}
})
async def get_payment_status(
    payment_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Get payment status from ЮКасса"""
    api_logger.info(f"Getting payment status for payment {payment_id}")
    
    try:
        if not payment_id:
            api_logger.warning("Payment ID is required")
            raise ValidationError("Payment ID is required")
        
        payment_service = PaymentService(db)
        
        try:
            payment_info = await payment_service.get_payment_info(payment_id)
            
            if not payment_info:
                api_logger.warning(f"Payment not found: {payment_id}")
                raise ResourceNotFoundError("Payment", payment_id)
            
            # Log payment info retrieval
            try:
                logging_service = LoggingService(db)
                await logging_service.log_event(
                    log_type=LogType.PAYMENT,
                    message="Получение информации о платеже",
                    details=f"Payment ID: {payment_id}, Статус: {payment_info.get('status', 'unknown')}"
                )
            except Exception as e:
                api_logger.warning(f"Failed to log payment info retrieval: {str(e)}")
            
            api_logger.info(f"Retrieved payment status for payment {payment_id}: {payment_info.get('status')}")
            return payment_info
            
        except YookassaAPIError as e:
            # Let the middleware handle this
            raise
            
    except ResourceNotFoundError as e:
        # Let the middleware handle this
        raise
    except ValidationError as e:
        # Let the middleware handle this
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting payment status for {payment_id}", e)
        raise PaymentError(f"Failed to get payment status: {str(e)}")