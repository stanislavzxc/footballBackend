"""
API endpoints for refund management
"""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from database import get_db, RefundRequest, User
from services.payment_service import PaymentService
from services.logging_service import LoggingService
from database.models import LogType, LogLevel
from exceptions import PaymentError, ResourceNotFoundError, YookassaAPIError
from logger import api_logger, log_exception

router = APIRouter(prefix="/refunds", tags=["refunds"])


@router.get("/status/{refund_request_id}")
async def get_refund_status(
    refund_request_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get refund status and processing information"""
    api_logger.info(f"Getting refund status for request {refund_request_id}")
    
    try:
        # Get refund request
        stmt = (
            select(RefundRequest)
            .options(selectinload(RefundRequest.user))
            .where(RefundRequest.id == refund_request_id)
        )
        result = await db.execute(stmt)
        refund_request = result.scalar_one_or_none()
        
        if not refund_request:
            api_logger.warning(f"Refund request not found: {refund_request_id}")
            raise ResourceNotFoundError("RefundRequest", str(refund_request_id))
        
        response_data = {
            "id": refund_request.id,
            "amount": float(refund_request.amount),
            "status": refund_request.status.value.lower(),
            "reason": refund_request.reason,
            "created_at": refund_request.created_at.isoformat(),
            "processed_at": refund_request.processed_at.isoformat() if refund_request.processed_at else None,
            "admin_notes": refund_request.admin_notes,
            "refund_id": refund_request.refund_id
        }
        
        # If refund was processed through YooKassa, get additional info
        if refund_request.refund_id:
            try:
                payment_service = PaymentService(db)
                yookassa_info = await payment_service.check_refund_status(refund_request.refund_id)
                
                if yookassa_info:
                    response_data.update({
                        "yookassa_status": yookassa_info.get("status"),
                        "expected_timeframe": yookassa_info.get("expected_timeframe"),
                        "status_description": yookassa_info.get("status_description")
                    })
                    
                    # Log status check
                    try:
                        logging_service = LoggingService(db)
                        await logging_service.log_event(
                            log_type=LogType.PAYMENT_REFUND,
                            message="Проверка статуса возврата",
                            user_id=refund_request.user_id,
                            match_id=refund_request.match_id,
                            details=f"Refund ID: {refund_request.refund_id}, Статус: {yookassa_info.get('status')}, Ожидаемые сроки: {yookassa_info.get('expected_timeframe')}"
                        )
                    except Exception as log_e:
                        api_logger.warning(f"Failed to log refund status check: {str(log_e)}")
                        
            except YookassaAPIError as e:
                api_logger.warning(f"YooKassa API error when checking refund {refund_request.refund_id}: {str(e)}")
                response_data["yookassa_error"] = "Не удалось получить актуальную информацию от платежной системы"
        
        return response_data
        
    except ResourceNotFoundError:
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting refund status for {refund_request_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get refund status"
        )


@router.get("/user/{user_id}")
async def get_user_refunds(
    user_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get all refund requests for a user"""
    api_logger.info(f"Getting refunds for user {user_id}")
    
    try:
        # Get user's refund requests
        stmt = (
            select(RefundRequest)
            .where(RefundRequest.user_id == user_id)
            .order_by(RefundRequest.created_at.desc())
        )
        result = await db.execute(stmt)
        refunds = result.scalars().all()
        
        refund_list = []
        for refund in refunds:
            refund_data = {
                "id": refund.id,
                "amount": float(refund.amount),
                "status": refund.status.value.lower(),
                "reason": refund.reason,
                "created_at": refund.created_at.isoformat(),
                "processed_at": refund.processed_at.isoformat() if refund.processed_at else None,
                "match_id": refund.match_id,
                "refund_id": refund.refund_id
            }
            
            # Add YooKassa status if available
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
        
        return {
            "refunds": refund_list,
            "total": len(refund_list)
        }
        
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when getting refunds for user {user_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get user refunds"
        )


@router.get("/timeframes")
async def get_refund_timeframes():
    """Get information about refund processing timeframes"""
    return {
        "timeframes": {
            "instant": {
                "name": "Мгновенный возврат",
                "duration": "Несколько минут",
                "conditions": "Возврат создан в день платежа, до зачисления средств на счет продавца"
            },
            "fast": {
                "name": "Быстрый возврат", 
                "duration": "1-3 рабочих дня",
                "conditions": "Возврат создан в течение 1-2 дней после платежа"
            },
            "standard": {
                "name": "Стандартный возврат",
                "duration": "3-5 рабочих дней", 
                "conditions": "Обычный срок для большинства возвратов"
            },
            "extended": {
                "name": "Расширенный срок",
                "duration": "До 30 дней",
                "conditions": "В редких случаях, зависит от банка получателя"
            }
        },
        "factors": [
            "Время создания возврата относительно платежа",
            "Статус зачисления средств на счет продавца", 
            "Тип банковской карты получателя",
            "Политика банка-эмитента карты",
            "Выходные и праздничные дни"
        ],
        "note": "Точные сроки зависят от платежной системы и банка. В большинстве случаев возврат происходит в течение 3-5 рабочих дней."
    }