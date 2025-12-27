"""
Управление матчами - админ API
"""
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import SQLAlchemyError

from database import get_db, Match, MatchResult, MatchStatus, User
from services.match_service import MatchService
from services.notification_service import NotificationService
from exceptions import (
    ResourceNotFoundError, 
    ValidationError, 
    MatchError,
    DatabaseError
)
from logger import api_logger, log_exception
from api.schemas import (
    MatchCreateRequest, 
    MatchResponse, 
    MatchResultRequest,
    MatchListResponse,
    ErrorResponse
)
from api.common import BotManager, handle_api_errors, APIConstants
from .auth import verify_admin

router = APIRouter(prefix="/matches", tags=["admin-matches"])


@router.post("", response_model=MatchResponse, status_code=status.HTTP_201_CREATED, responses={
    400: {"model": ErrorResponse, "description": "Bad Request"},
    401: {"model": ErrorResponse, "description": "Unauthorized"},
    403: {"model": ErrorResponse, "description": "Forbidden"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"}
})
async def create_match(
    match_data: MatchCreateRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Создать новый матч с автоматическим расчетом количества мест"""
    api_logger.info(f"Creating match on {match_data.date} at venue {match_data.venue_id}")
    
    try:
        # Валидация цены
        if match_data.price <= 0:
            api_logger.warning(f"Invalid price: {match_data.price}")
            raise ValidationError("Price must be greater than 0")
        
        # Валидация времени
        if match_data.end_time <= match_data.start_time:
            api_logger.warning("Invalid match times: end_time must be after start_time")
            raise ValidationError("End time must be after start time")
        
        # Проверяем время с учетом московского часового пояса
        from utils.time_utils import get_moscow_time, moscow_to_utc_naive
        
        moscow_now = get_moscow_time()
        # Если время матча приходит без timezone info, считаем что это московское время
        if match_data.start_time.tzinfo is None:
            # Время без timezone - считаем московским и конвертируем в UTC для сравнения
            match_start_utc = moscow_to_utc_naive(moscow_now.replace(
                year=match_data.start_time.year,
                month=match_data.start_time.month,
                day=match_data.start_time.day,
                hour=match_data.start_time.hour,
                minute=match_data.start_time.minute,
                second=match_data.start_time.second,
                microsecond=match_data.start_time.microsecond
            ))
            moscow_now_utc = moscow_to_utc_naive(moscow_now)
            
            if match_start_utc <= moscow_now_utc:
                api_logger.warning("Invalid match time: match must be scheduled for the future")
                raise ValidationError("Match must be scheduled for the future")
        else:
            # Время с timezone info - сравниваем напрямую
            if match_data.start_time <= moscow_now:
                api_logger.warning("Invalid match time: match must be scheduled for the future")
                raise ValidationError("Match must be scheduled for the future")
        
        try:
            # Проверяем существование площадки
            from database import Venue
            venue_stmt = select(Venue).where(Venue.id == match_data.venue_id)
            venue_result = await db.execute(venue_stmt)
            venue = venue_result.scalar_one_or_none()
            
            if not venue:
                api_logger.warning(f"Venue not found: {match_data.venue_id}")
                raise ResourceNotFoundError("Venue", str(match_data.venue_id))
            
            match_service = MatchService(db)
            
            # Конвертируем время в UTC для сохранения в БД
            from utils.time_utils import moscow_to_utc_naive
            import pytz
            
            moscow_tz = pytz.timezone('Europe/Moscow')
            
            # Если время приходит без timezone info, считаем что это московское время
            if match_data.start_time.tzinfo is None:
                start_time_moscow = moscow_tz.localize(match_data.start_time)
                start_time_utc = moscow_to_utc_naive(start_time_moscow)
            else:
                start_time_utc = moscow_to_utc_naive(match_data.start_time)
            
            if match_data.end_time.tzinfo is None:
                end_time_moscow = moscow_tz.localize(match_data.end_time)
                end_time_utc = moscow_to_utc_naive(end_time_moscow)
            else:
                end_time_utc = moscow_to_utc_naive(match_data.end_time)
            
            # Создаем матч с UTC временем
            match = await match_service.create_match(
                date=match_data.date,
                start_time=start_time_utc,
                end_time=end_time_utc,
                venue_id=match_data.venue_id
            )
            
            # Устанавливаем цену
            match.price = match_data.price
            match.description = match_data.description
            await db.commit()
            
            # Получаем матч с информацией о площадке
            try:
                stmt = (
                    select(Match)
                    .options(
                        selectinload(Match.venue),
                        selectinload(Match.results).selectinload(MatchResult.best_player),
                        selectinload(Match.results).selectinload(MatchResult.best_goal_player),
                        selectinload(Match.results).selectinload(MatchResult.best_save_player)
                    )
                    .where(Match.id == match.id)
                )
                result = await db.execute(stmt)
                match_with_venue = result.scalar_one()
                
                api_logger.info(f"Match created successfully: ID {match.id}")
                return MatchResponse.from_orm(match_with_venue)
                
            except SQLAlchemyError as e:
                log_exception(api_logger, f"Database error when fetching created match {match.id}", e)
                raise DatabaseError(f"Error fetching created match: {str(e)}")
                
        except ResourceNotFoundError as e:
            raise
        except MatchError as e:
            raise
        except SQLAlchemyError as e:
            log_exception(api_logger, "Database error when creating match", e)
            raise DatabaseError(f"Error creating match: {str(e)}")
            
    except ValidationError as e:
        raise
    except (ResourceNotFoundError, MatchError, DatabaseError) as e:
        raise
    except Exception as e:
        log_exception(api_logger, "Unexpected error when creating match", e)
        raise MatchError(f"Failed to create match: {str(e)}")


@router.get("/{match_id}", response_model=MatchResponse)
async def get_match(
    match_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить информацию о конкретном матче с результатами"""
    try:
        # Получаем матч с результатами
        stmt = (
            select(Match)
            .options(
                selectinload(Match.venue),
                selectinload(Match.results).selectinload(MatchResult.best_player),
                selectinload(Match.results).selectinload(MatchResult.best_goal_player),
                selectinload(Match.results).selectinload(MatchResult.best_save_player)
            )
            .where(Match.id == match_id)
        )
        result = await db.execute(stmt)
        match = result.scalar_one_or_none()
        
        if not match:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Match not found"
            )
        
        return MatchResponse.from_orm(match)
        
    except HTTPException:
        raise
    except Exception as e:
        log_exception(api_logger, f"Error fetching match {match_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch match: {str(e)}"
        )


@router.put("/{match_id}", response_model=MatchResponse)
async def update_match(
    match_id: int,
    match_data: MatchCreateRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Обновить информацию о матче"""
    api_logger.info(f"Admin {admin.id} updating match {match_id}")
    
    try:
        match_service = MatchService(db)
        match = await match_service.get_match_by_id(match_id)
        
        if not match:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Match not found"
            )
        
        # Обновляем поля
        match.date = match_data.date
        match.start_time = match_data.start_time
        match.end_time = match_data.end_time
        match.venue_id = match_data.venue_id
        match.price = match_data.price
        match.description = match_data.description
        
        await db.commit()
        await db.refresh(match)
        
        api_logger.info(f"Match {match_id} updated successfully")
        
        return MatchResponse.from_orm(match)
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error updating match {match_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update match: {str(e)}"
        )


@router.get("", response_model=MatchListResponse, responses={
    401: {"model": ErrorResponse, "description": "Unauthorized"},
    403: {"model": ErrorResponse, "description": "Forbidden"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"}
})
async def get_matches(
    skip: int = 0,
    limit: int = 100,
    status_filter: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить список матчей с фильтрацией"""
    api_logger.info(f"Getting matches list with status filter: {status_filter}")
    
    try:
        try:
            # Строим запрос
            stmt = (
                select(Match)
                .options(
                    selectinload(Match.venue),
                    selectinload(Match.results).selectinload(MatchResult.best_player),
                    selectinload(Match.results).selectinload(MatchResult.best_goal_player),
                    selectinload(Match.results).selectinload(MatchResult.best_save_player)
                )
                .order_by(Match.start_time.desc())
            )
            
            # Применяем фильтр по статусу
            if status_filter:
                try:
                    # Преобразуем строку в enum
                    status_enum = MatchStatus(status_filter)
                    stmt = stmt.where(Match.status == status_enum)
                except ValueError:
                    api_logger.warning(f"Invalid status filter: {status_filter}")
                    # Игнорируем неправильный фильтр
            
            # Получаем общее количество
            count_stmt = select(func.count(Match.id))
            if status_filter:
                try:
                    status_enum = MatchStatus(status_filter)
                    count_stmt = count_stmt.where(Match.status == status_enum)
                except ValueError:
                    pass
            
            total_result = await db.execute(count_stmt)
            total = total_result.scalar()
            
            # Применяем пагинацию
            stmt = stmt.offset(skip).limit(limit)
            
            result = await db.execute(stmt)
            matches = result.scalars().all()
            
            api_logger.info(f"Found {len(matches)} matches (total: {total})")
            
            return MatchListResponse(
                matches=[MatchResponse.from_orm(match) for match in matches],
                total=total
            )
            
        except SQLAlchemyError as e:
            log_exception(api_logger, "Database error when fetching matches", e)
            raise DatabaseError(f"Error fetching matches: {str(e)}")
            
    except DatabaseError as e:
        raise
    except Exception as e:
        log_exception(api_logger, "Unexpected error when fetching matches", e)
        raise MatchError(f"Failed to fetch matches: {str(e)}")


@router.put("/{match_id}/results", response_model=MatchResponse, responses={
    400: {"model": ErrorResponse, "description": "Bad Request"},
    401: {"model": ErrorResponse, "description": "Unauthorized"},
    403: {"model": ErrorResponse, "description": "Forbidden"},
    404: {"model": ErrorResponse, "description": "Match not found"},
    500: {"model": ErrorResponse, "description": "Internal Server Error"}
})
async def update_match_results(
    match_id: int,
    result_data: MatchResultRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Внести результаты матча и установить статус 'завершен'"""
    api_logger.info(f"Updating match results for match {match_id}")
    
    try:
        try:
            # Получаем матч
            stmt = (
                select(Match)
                .options(
                    selectinload(Match.venue),
                    selectinload(Match.results).selectinload(MatchResult.best_player),
                    selectinload(Match.results).selectinload(MatchResult.best_save_player),
                    selectinload(Match.results).selectinload(MatchResult.best_goal_player)
                )
                .where(Match.id == match_id)
            )
            result = await db.execute(stmt)
            match = result.scalar_one_or_none()
            
            if not match:
                api_logger.warning(f"Match not found: {match_id}")
                raise ResourceNotFoundError("Match", str(match_id))
            
            # Проверяем существующие результаты для определения операции (создание/обновление)
            result_stmt = select(MatchResult).where(MatchResult.match_id == match_id)
            existing_result_check = await db.execute(result_stmt)
            has_existing_results = existing_result_check.scalar_one_or_none() is not None
            
            # Валидируем ID игроков если указаны
            for player_field, player_id in [
                ("best_player_id", result_data.best_player_id),
                ("best_goal_player_id", result_data.best_goal_player_id),
                ("best_save_player_id", result_data.best_save_player_id)
            ]:
                if player_id:
                    user_stmt = select(User).where(User.id == player_id)
                    user_result = await db.execute(user_stmt)
                    if not user_result.scalar_one_or_none():
                        api_logger.warning(f"{player_field} not found: {player_id}")
                        raise ResourceNotFoundError(f"User ({player_field})", str(player_id))
            
            try:
                # Создаем или обновляем результат матча
                result_stmt = select(MatchResult).where(MatchResult.match_id == match_id)
                existing_result = await db.execute(result_stmt)
                match_result = existing_result.scalar_one_or_none()
                
                if match_result:
                    # Обновляем существующий результат
                    api_logger.info(f"Updating existing match result for match {match_id}")
                    match_result.winning_team = result_data.winning_team
                    match_result.red_team_score = result_data.red_team_score or 0
                    match_result.green_team_score = result_data.green_team_score or 0
                    match_result.blue_team_score = result_data.blue_team_score or 0
                    match_result.best_player_id = result_data.best_player_id
                    match_result.best_goal_player_id = result_data.best_goal_player_id
                    match_result.best_save_player_id = result_data.best_save_player_id
                    match_result.notes = result_data.notes
                else:
                    # Создаем новый результат
                    api_logger.info(f"Creating new match result for match {match_id}")
                    match_result = MatchResult(
                        match_id=match_id,
                        winning_team=result_data.winning_team,
                        red_team_score=result_data.red_team_score or 0,
                        green_team_score=result_data.green_team_score or 0,
                        blue_team_score=result_data.blue_team_score or 0,
                        best_player_id=result_data.best_player_id,
                        best_goal_player_id=result_data.best_goal_player_id,
                        best_save_player_id=result_data.best_save_player_id,
                        notes=result_data.notes
                    )
                    db.add(match_result)
                
                # Обновляем статус матча на завершенный
                match_service = MatchService(db)
                await match_service.complete_match(match_id)
                
                # Сохраняем изменения
                await db.commit()
                await db.refresh(match)
                
                # Обновляем статистику игроков
                try:
                    from services.stats_service import StatsService
                    api_logger.info(f"Updating player statistics for match {match_id}")
                    stats_service = StatsService(db)
                    await stats_service.update_match_stats(match_id)
                except Exception as stats_e:
                    # Логируем, но продолжаем - статистику можно обновить позже
                    log_exception(api_logger, f"Error updating player statistics for match {match_id}", stats_e)
                
                # Отправляем уведомления участникам
                try:
                    api_logger.info(f"Sending match result notifications for match {match_id}")
                    notification_service = NotificationService(db)
                    # Используем общий менеджер бота
                    bot = BotManager.get_bot()
                    await notification_service.send_match_results(match_id, bot)
                except Exception as notif_e:
                    # Логируем, но продолжаем - уведомления не критичны
                    log_exception(api_logger, f"Error sending match result notifications for match {match_id}", notif_e)
                
                api_logger.info(f"Successfully updated match results for match {match_id}")
                return MatchResponse.from_orm(match)
                
            except SQLAlchemyError as e:
                await db.rollback()
                log_exception(api_logger, f"Database error when updating match results for match {match_id}", e)
                raise DatabaseError(f"Error updating match results: {str(e)}")
                
        except ResourceNotFoundError as e:
            raise
        except ValidationError as e:
            raise
        except SQLAlchemyError as e:
            await db.rollback()
            log_exception(api_logger, f"Database error when processing match results for match {match_id}", e)
            raise DatabaseError(f"Error processing match results: {str(e)}")
            
    except (ResourceNotFoundError, ValidationError, DatabaseError) as e:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Unexpected error when updating match results for match {match_id}", e)
        raise MatchError(f"Failed to update match results: {str(e)}")


@router.get("/{match_id}/registrations")
async def get_match_registrations(
    match_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить список регистраций для матча"""
    try:
        from database import Registration
        from sqlalchemy.orm import selectinload
        
        stmt = (
            select(Registration)
            .options(selectinload(Registration.user))
            .where(Registration.match_id == match_id)
            .order_by(Registration.registered_at)
        )
        
        result = await db.execute(stmt)
        registrations = result.scalars().all()
        
        return [
            {
                "id": reg.id,
                "user_id": reg.user_id,
                "type": reg.type.value,
                "payment_status": reg.payment_status.value if reg.payment_status else None,
                "registered_at": reg.registered_at.isoformat(),
                "user": {
                    "id": reg.user.id,
                    "telegram_id": reg.user.telegram_id,
                    "username": reg.user.username,
                    "full_name": reg.user.full_name
                } if reg.user else None
            }
            for reg in registrations
        ]
        
    except Exception as e:
        log_exception(api_logger, f"Error fetching registrations for match {match_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch registrations: {str(e)}"
        )


@router.post("/{match_id}/add-player")
async def add_player_to_match(
    match_id: int,
    player_data: dict,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Ручное добавление игрока к матчу администратором"""
    api_logger.info(f"Admin {admin.id} adding player to match {match_id}")
    
    try:
        username = player_data.get("username")
        if not username:
            raise ValidationError("Username is required")
        
        # Убираем @ если есть
        username = username.replace("@", "").strip()
        
        # Ищем пользователя по username
        user_stmt = select(User).where(User.username == username)
        user_result = await db.execute(user_stmt)
        user = user_result.scalar_one_or_none()
        
        if not user:
            raise ResourceNotFoundError("User", username)
        
        # Проверяем существование матча
        match_stmt = select(Match).where(Match.id == match_id)
        match_result = await db.execute(match_stmt)
        match = match_result.scalar_one_or_none()
        
        if not match:
            raise ResourceNotFoundError("Match", str(match_id))
        
        # Проверяем, не записан ли уже пользователь
        from database import Registration
        existing_stmt = select(Registration).where(
            Registration.match_id == match_id,
            Registration.user_id == user.id
        )
        existing_result = await db.execute(existing_stmt)
        existing_registration = existing_result.scalar_one_or_none()
        
        if existing_registration:
            raise ValidationError("User is already registered for this match")
        
        # Используем сервис регистрации для добавления игрока
        from services.registration_service import RegistrationService
        registration_service = RegistrationService(db)
        
        registration = await registration_service.register_user(
            match_id=match_id,
            user_id=user.id,
            admin_override=True  # Флаг что это админское добавление
        )
        
        if not registration:
            raise ValidationError("Failed to register user for match")
        
        # Если игрок попал в основной список, помечаем как оплаченный (админское добавление)
        if registration.type.value == "main_list":
            from database.models import PaymentStatus
            registration.payment_status = PaymentStatus.paid
            await db.commit()
        
        api_logger.info(f"Player {username} added to match {match_id} by admin {admin.id}")
        
        return {
            "id": registration.id,
            "match_id": registration.match_id,
            "user_id": registration.user_id,
            "type": registration.type.value,
            "payment_status": registration.payment_status.value if registration.payment_status else None,
            "registered_at": registration.registered_at.isoformat()
        }
        
    except (ResourceNotFoundError, ValidationError) as e:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error adding player to match {match_id}", e)
        raise MatchError(f"Failed to add player to match: {str(e)}")


@router.delete("/{match_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_match(
    match_id: int,
    force: bool = False,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Удалить матч (с возможностью принудительного удаления)"""
    api_logger.info(f"Deleting match {match_id} (force: {force})")
    
    try:
        # Получаем матч
        stmt = select(Match).where(Match.id == match_id)
        result = await db.execute(stmt)
        match = result.scalar_one_or_none()
        
        if not match:
            raise ResourceNotFoundError("Match", str(match_id))
        
        # Проверяем, есть ли записи на матч (только если не force)
        if not force:
            from database import Registration
            reg_stmt = select(func.count(Registration.id)).where(Registration.match_id == match_id)
            reg_result = await db.execute(reg_stmt)
            registration_count = reg_result.scalar()
            
            if registration_count > 0:
                raise ValidationError("Cannot delete match with existing registrations. Use force=true to override.")
        else:
            # При force удаляем все связанные записи
            from database import Registration, RefundRequest, SystemLog, Notification
            
            # Удаляем регистрации
            reg_delete_stmt = Registration.__table__.delete().where(Registration.match_id == match_id)
            await db.execute(reg_delete_stmt)
            
            # Удаляем заявки на возврат
            refund_delete_stmt = RefundRequest.__table__.delete().where(RefundRequest.match_id == match_id)
            await db.execute(refund_delete_stmt)
            
            # Обнуляем match_id в системных логах
            log_update_stmt = SystemLog.__table__.update().where(SystemLog.match_id == match_id).values(match_id=None)
            await db.execute(log_update_stmt)
            
            # Обнуляем related_match_id в уведомлениях
            notif_update_stmt = Notification.__table__.update().where(Notification.related_match_id == match_id).values(related_match_id=None)
            await db.execute(notif_update_stmt)
            
            api_logger.info(f"Cleaned up all related records for match {match_id}")
        
        # Удаляем матч
        await db.delete(match)
        await db.commit()
        
        api_logger.info(f"Match {match_id} deleted successfully")
        
    except (ResourceNotFoundError, ValidationError) as e:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error deleting match {match_id}", e)
        raise MatchError(f"Failed to delete match: {str(e)}")