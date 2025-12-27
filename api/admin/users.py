"""
Управление пользователями - админ API
"""
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from database import get_db, User, Registration, RegistrationType
from services.registration_service import RegistrationService
from services.notification_service import NotificationService
from exceptions import ResourceNotFoundError, RegistrationError, DatabaseError
from logger import api_logger, log_exception
from api.schemas import (
    UserResponse,
    RegistrationResponse,
    RegistrationListResponse,
    ErrorResponse
)
from api.common import BotManager, handle_api_errors, APIConstants, DatabaseManager
from .auth import verify_admin

router = APIRouter(prefix="/users", tags=["admin-users"])


@router.get("/stats")
async def get_users_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить статистику пользователей"""
    try:
        # Общее количество пользователей
        total_users_stmt = select(func.count(User.id))
        total_users_result = await db.execute(total_users_stmt)
        total_users = total_users_result.scalar()
        
        # Пользователи с записями
        users_with_registrations_stmt = select(func.count(func.distinct(Registration.user_id)))
        users_with_registrations_result = await db.execute(users_with_registrations_stmt)
        users_with_registrations = users_with_registrations_result.scalar()
        
        return {
            "total_users": total_users,
            "users_with_registrations": users_with_registrations,
            "users_without_registrations": total_users - users_with_registrations
        }
        
    except Exception as e:
        log_exception(api_logger, "Error fetching users stats", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch users stats: {str(e)}"
        )


@router.get("", response_model=List[UserResponse])
async def get_all_users(
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить список всех пользователей с пагинацией"""
    try:
        stmt = (
            select(User)
            .order_by(User.id.desc())
            .offset(skip)
            .limit(limit)
        )
        
        result = await db.execute(stmt)
        users = result.scalars().all()
        
        return [UserResponse.from_orm(user) for user in users]
        
    except Exception as e:
        log_exception(api_logger, "Error fetching users", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch users: {str(e)}"
        )


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить информацию о конкретном пользователе"""
    try:
        stmt = select(User).where(User.id == user_id)
        result = await db.execute(stmt)
        user = result.scalar_one_or_none()
        
        if not user:
            raise ResourceNotFoundError("User", str(user_id))
        
        return UserResponse.from_orm(user)
        
    except ResourceNotFoundError as e:
        raise
    except Exception as e:
        log_exception(api_logger, f"Error fetching user {user_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch user: {str(e)}"
        )


@router.get("/{user_id}/registrations", response_model=List[RegistrationResponse])
async def get_user_registrations(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить все записи пользователя"""
    try:
        # Проверяем существование пользователя
        user_stmt = select(User).where(User.id == user_id)
        user_result = await db.execute(user_stmt)
        user = user_result.scalar_one_or_none()
        
        if not user:
            raise ResourceNotFoundError("User", str(user_id))
        
        registration_service = RegistrationService(db)
        registrations = await registration_service.get_user_registrations(user_id)
        
        return [RegistrationResponse.from_orm(reg) for reg in registrations]
        
    except ResourceNotFoundError as e:
        raise
    except Exception as e:
        log_exception(api_logger, f"Error fetching user registrations for user {user_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch user registrations: {str(e)}"
        )


@router.get("/registrations/{match_id}", response_model=RegistrationListResponse, responses={
    401: {"model": ErrorResponse, "description": "Unauthorized"},
    403: {"model": ErrorResponse, "description": "Forbidden"},
    404: {"model": ErrorResponse, "description": "Match not found"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"}
})
async def get_match_registrations(
    match_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить все записи на конкретный матч, разделенные на основной список и резерв"""
    api_logger.info(f"Getting registrations for match {match_id}")
    
    try:
        try:
            # Проверяем существование матча
            from database import Match
            match_stmt = select(Match).where(Match.id == match_id)
            match_result = await db.execute(match_stmt)
            match = match_result.scalar_one_or_none()
            
            if not match:
                api_logger.warning(f"Match not found: {match_id}")
                raise ResourceNotFoundError("Match", str(match_id))
            
            # Получаем все записи на матч
            registration_service = RegistrationService(db)
            registrations = await registration_service.get_registrations_by_match(match_id)
            
            # Разделяем на основной список и резерв
            main_list = []
            reserve = []
            
            for reg in registrations:
                reg_response = RegistrationResponse.from_orm(reg)
                if reg.type == RegistrationType.MAIN_LIST:
                    main_list.append(reg_response)
                else:
                    reserve.append(reg_response)
            
            api_logger.info(f"Found {len(main_list)} main list and {len(reserve)} reserve registrations for match {match_id}")
            
            return RegistrationListResponse(
                main_list=main_list,
                reserve=reserve,
                total_main_list=len(main_list),
                total_reserve=len(reserve)
            )
            
        except Exception as e:
            log_exception(api_logger, f"Database error when fetching registrations for match {match_id}", e)
            raise DatabaseError(f"Error fetching registrations: {str(e)}")
            
    except ResourceNotFoundError as e:
        raise
    except DatabaseError as e:
        raise
    except Exception as e:
        log_exception(api_logger, f"Unexpected error when fetching registrations for match {match_id}", e)
        raise RegistrationError(f"Failed to fetch registrations: {str(e)}")


@router.delete("/registrations/{registration_id}", status_code=status.HTTP_204_NO_CONTENT, responses={
    401: {"model": ErrorResponse, "description": "Unauthorized"},
    403: {"model": ErrorResponse, "description": "Forbidden"},
    404: {"model": ErrorResponse, "description": "Registration not found"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"}
})
async def remove_player_registration(
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Удалить запись игрока и создать возврат если была оплата"""
    api_logger.info(f"Removing registration {registration_id}")
    
    try:
        try:
            # Получаем запись с информацией о пользователе и матче
            stmt = (
                select(Registration)
                .options(selectinload(Registration.user), selectinload(Registration.match))
                .where(Registration.id == registration_id)
            )
            result = await db.execute(stmt)
            registration = result.scalar_one_or_none()
            
            if not registration:
                api_logger.warning(f"Registration not found: {registration_id}")
                raise ResourceNotFoundError("Registration", str(registration_id))
            
            # Сохраняем тип записи перед удалением
            was_main_list = registration.type == RegistrationType.MAIN_LIST
            match_id = registration.match_id
            
            # Перед удалением регистрации нужно разорвать связи с refund_requests
            # Устанавливаем registration_id в NULL у всех связанных refund_requests
            from database import PaymentStatus, RefundRequest, RefundStatus
            refund_update_stmt = (
                select(RefundRequest)
                .where(RefundRequest.registration_id == registration_id)
            )
            refund_result = await db.execute(refund_update_stmt)
            existing_refunds = refund_result.scalars().all()
            
            for refund in existing_refunds:
                refund.registration_id = None
                api_logger.info(f"Unlinked refund request {refund.id} from registration {registration_id}")
            
            # Проверяем, нужен ли возврат (оплаченная запись)
            # Админ может удалять игроков в ЛЮБОЕ ВРЕМЯ, независимо от 10-часового лимита
            # Создаем возврат если была оплата (даже если не запросил возврат)
            needs_refund = (
                registration.payment_status == PaymentStatus.PAID
            )
            
            # Создаем запрос на возврат если нужно
            # Используем payment_amount если есть, иначе цену матча
            # НЕ устанавливаем registration_id, так как регистрация будет удалена
            if needs_refund:
                refund_amount = registration.payment_amount
                if refund_amount is None or refund_amount == 0:
                    # Если payment_amount не установлен, используем цену матча
                    refund_amount = registration.match.price
                
                api_logger.info(f"Creating refund request for registration {registration_id} (admin removal), amount: {refund_amount}")
                refund_request = RefundRequest(
                    user_id=registration.user_id,
                    match_id=registration.match_id,
                    registration_id=None,  # Не устанавливаем, так как регистрация будет удалена
                    amount=refund_amount,
                    status=RefundStatus.PENDING,
                    reason="Admin removed registration"
                )
                db.add(refund_request)
            
            # Удаляем запись
            await db.delete(registration)
            await db.commit()
            
            # Если это был игрок из основного списка, уведомляем резерв
            if was_main_list:
                try:
                    api_logger.info(f"Notifying reserve players about free spot for match {match_id}")
                    notification_service = NotificationService(db)
                    # Используем общий менеджер бота
                    bot = BotManager.get_bot()
                    await notification_service.send_to_reserve(match_id, bot)
                except Exception as notif_e:
                    # Логируем, но продолжаем - уведомления не критичны
                    log_exception(api_logger, f"Error notifying reserve players for match {match_id}", notif_e)
            
            api_logger.info(f"Successfully removed registration {registration_id}")
            return None
            
        except Exception as e:
            await db.rollback()
            log_exception(api_logger, f"Database error when removing registration {registration_id}", e)
            raise DatabaseError(f"Error removing registration: {str(e)}")
            
    except ResourceNotFoundError as e:
        raise
    except DatabaseError as e:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Unexpected error when removing registration {registration_id}", e)
        raise RegistrationError(f"Failed to remove registration: {str(e)}")


@router.put("/{user_id}/admin", status_code=status.HTTP_200_OK)
async def toggle_admin_status(
    user_id: int,
    make_admin: bool,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Изменить статус администратора пользователя"""
    try:
        stmt = select(User).where(User.id == user_id)
        result = await db.execute(stmt)
        user = result.scalar_one_or_none()
        
        if not user:
            raise ResourceNotFoundError("User", str(user_id))
        
        # Нельзя убрать админские права у самого себя
        if user.id == admin.id and not make_admin:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot remove admin rights from yourself"
            )
        
        user.is_admin = make_admin
        await db.commit()
        
        api_logger.info(f"User {user_id} admin status changed to {make_admin} by admin {admin.id}")
        
        return {
            "message": f"User admin status updated to {make_admin}",
            "user_id": user_id,
            "is_admin": make_admin
        }
        
    except ResourceNotFoundError as e:
        raise
    except HTTPException as e:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error updating admin status for user {user_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update admin status: {str(e)}"
        )