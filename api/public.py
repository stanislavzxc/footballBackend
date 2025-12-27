"""Public API endpoints for users"""
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload

from database import get_db, Match, MatchStatus, Registration, RegistrationType, User, UserStats, MatchResult
from services.registration_service import RegistrationService
from services.match_service import MatchService
from services.logging_service import LoggingService
from database.models import LogType
from api.schemas import (
    MatchResponse, 
    MatchListResponse,
    RegistrationResponse,
    RegistrationCreateRequest,
    UserResponse,
    UserStatsResponse,
    ErrorResponse
)
from logger import api_logger

router = APIRouter(prefix="/public", tags=["public"])


@router.get("/matches", response_model=MatchListResponse)
async def get_matches(
    limit: int = 6,
    status: Optional[str] = Query(None, description="Filter by match status"),
    db: AsyncSession = Depends(get_db)
):
    """Get matches with optional status filter"""
    try:
        match_service = MatchService(db)
        
        if status == "completed":
            # Get completed matches for history with results
            stmt = (
                select(Match)
                .options(
                    selectinload(Match.venue),
                    selectinload(Match.results).selectinload(MatchResult.best_player),
                    selectinload(Match.results).selectinload(MatchResult.best_goal_player),
                    selectinload(Match.results).selectinload(MatchResult.best_save_player)
                )
                .where(Match.status == MatchStatus.completed)
                .order_by(Match.start_time.desc())
                .limit(limit)
            )
            result = await db.execute(stmt)
            matches = result.scalars().all()
        else:
            # Get upcoming matches (open status and more than 30 minutes before start)
            matches = await match_service.get_upcoming_matches()
        
        return MatchListResponse(
            matches=[MatchResponse.from_orm(match) for match in matches],
            total=len(matches)
        )
    except Exception as e:
        api_logger.error(f"Error fetching matches: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch matches"
        )


@router.get("/matches/{match_id}", response_model=MatchResponse)
async def get_match_details(
    match_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get match details with registrations count"""
    try:
        match_service = MatchService(db)
        match = await match_service.get_match_by_id(match_id)
        
        if not match:
            raise HTTPException(
                status_code=404,
                detail="Match not found"
            )
        
        return MatchResponse.from_orm(match)
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error fetching match {match_id}: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch match details"
        )


@router.post("/register", response_model=RegistrationResponse)
async def register_for_match(
    registration_data: RegistrationCreateRequest,
    db: AsyncSession = Depends(get_db)
):
    """Register user for a match"""
    try:
        from services.user_service import UserService
        
        # registration_data.user_id на самом деле содержит telegram_id
        telegram_id = registration_data.user_id
        
        # Добавляем отладочный вывод
        api_logger.info(f"Attempting to register user with telegram_id {telegram_id} for match {registration_data.match_id}")
        
        # Получаем пользователя по telegram_id
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            api_logger.error(f"User with telegram_id {telegram_id} not found")
            raise HTTPException(
                status_code=404,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        # Проверяем, существует ли матч
        from database import Match
        
        match_stmt = select(Match).where(Match.id == registration_data.match_id)
        match_result = await db.execute(match_stmt)
        match = match_result.scalar_one_or_none()
        
        if not match:
            api_logger.error(f"Match {registration_data.match_id} not found")
            raise HTTPException(
                status_code=404,
                detail=f"Match {registration_data.match_id} not found"
            )
        
        api_logger.info(f"User and match found, proceeding with registration")
        
        registration_service = RegistrationService(db)
        
        registration = await registration_service.register_user(
            match_id=registration_data.match_id,
            user_id=user.id
        )
        
        if not registration:
            api_logger.error(f"Registration failed - user may already be registered or match is closed")
            raise HTTPException(
                status_code=400,
                detail="Unable to register for this match"
            )
        
        api_logger.info(f"Registration successful with ID {registration.id}")
        
        # Логируем регистрацию
        try:
            logging_service = LoggingService(db)
            await logging_service.log_user_registration(
                user_id=user.id,
                match_id=registration_data.match_id
            )
        except Exception as log_error:
            api_logger.warning(f"Failed to log registration: {log_error}")
        
        # Формируем ответ с дополнительной информацией для фронтенда
        response_data = {
            "id": registration.id,
            "match_id": registration.match_id,
            "user_id": registration.user_id,
            "type": registration.type.value,
            "payment_status": registration.payment_status.value if registration.payment_status else None,
            "registered_at": registration.registered_at.isoformat(),
            "payment_url": getattr(registration, 'payment_url', None)  # URL для оплаты если есть
        }
        
        return response_data
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        api_logger.error(f"Error registering user: {str(e)}\n{error_trace}")
        raise HTTPException(
            status_code=500,
            detail="Registration failed"
        )


@router.delete("/registrations/{registration_id}")
async def cancel_registration(
    registration_id: int,
    telegram_id: int = Query(..., description="Telegram user ID"),
    db: AsyncSession = Depends(get_db)
):
    """Cancel user registration (with 10-hour limit)"""
    try:
        from services.user_service import UserService
        
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            raise HTTPException(
                status_code=404,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        registration_service = RegistrationService(db)
        
        success = await registration_service.cancel_registration(
            registration_id=registration_id,
            user_id=user.id
        )
        
        if not success:
            raise HTTPException(
                status_code=400,
                detail="Cannot cancel registration (less than 10 hours before match or registration not found)"
            )
        
        # Логируем отмену регистрации
        try:
            logging_service = LoggingService(db)
            await logging_service.log_event(
                log_type=LogType.CANCELLATION,
                message="Пользователь отменил регистрацию",
                user_id=user.id,
                details=f"Registration ID: {registration_id}"
            )
        except Exception as log_error:
            api_logger.warning(f"Failed to log cancellation: {log_error}")
        
        # Добавляем дополнительное логирование для отладки
        api_logger.info(f"Registration {registration_id} cancelled successfully for user {user.id} (telegram_id: {telegram_id})")
        
        return {"message": "Registration cancelled successfully"}
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error cancelling registration: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to cancel registration"
        )


@router.delete("/register/{match_id}")
async def cancel_registration_by_match(
    match_id: int,
    telegram_id: int = Query(..., description="Telegram user ID"),
    db: AsyncSession = Depends(get_db)
):
    """Cancel user registration by match_id (with 10-hour limit)"""
    try:
        from services.user_service import UserService
        
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            raise HTTPException(
                status_code=404,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        # Находим регистрацию пользователя на этот матч
        stmt = select(Registration).where(
            and_(
                Registration.match_id == match_id,
                Registration.user_id == user.id
            )
        )
        result = await db.execute(stmt)
        registration = result.scalar_one_or_none()
        
        if not registration:
            raise HTTPException(
                status_code=404,
                detail="Registration not found"
            )
        
        registration_service = RegistrationService(db)
        
        success = await registration_service.cancel_registration(
            registration_id=registration.id,
            user_id=user.id
        )
        
        if not success:
            raise HTTPException(
                status_code=400,
                detail="Cannot cancel registration (less than 10 hours before match or registration not found)"
            )
        
        # Логируем отмену регистрации
        try:
            logging_service = LoggingService(db)
            await logging_service.log_user_cancellation(
                user_id=user.id,
                match_id=match_id
            )
        except Exception as log_error:
            api_logger.warning(f"Failed to log cancellation: {log_error}")
        
        # Добавляем дополнительное логирование для отладки
        api_logger.info(f"Registration {registration.id} cancelled successfully for user {user.id} (telegram_id: {telegram_id}) on match {match_id}")
        
        return {"message": "Registration cancelled successfully"}
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error cancelling registration: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to cancel registration"
        )


@router.get("/users/{telegram_id}/registrations")
async def get_user_registrations(
    telegram_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get user's registrations with match details (upcoming and recent)"""
    try:
        from services.user_service import UserService
        
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            api_logger.warning(f"User with telegram_id {telegram_id} not found when fetching registrations")
            raise HTTPException(
                status_code=404,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        # Получаем регистрации с информацией о матчах и площадках
        stmt = (
            select(Registration)
            .options(
                selectinload(Registration.match).selectinload(Match.venue),
                selectinload(Registration.match).selectinload(Match.results)
            )
            .where(Registration.user_id == user.id)
            .order_by(Registration.registered_at.desc())
        )
        
        result = await db.execute(stmt)
        registrations = result.scalars().all()
        
        # Формируем ответ с полной информацией
        from utils.time_utils import utc_naive_to_moscow
        
        registrations_data = []
        for reg in registrations:
            match = reg.match
            venue = match.venue if match else None
            
            # Конвертируем UTC время из БД в московское для фронтенда
            moscow_start_time = utc_naive_to_moscow(match.start_time) if match else None
            moscow_end_time = utc_naive_to_moscow(match.end_time) if match else None
            
            registration_data = {
                "id": reg.id,
                "match_id": reg.match_id,
                "type": reg.type.value,
                "payment_status": reg.payment_status.value if reg.payment_status else None,
                "registered_at": reg.registered_at.isoformat(),
                "match": {
                    "id": match.id,
                    "date": match.date.isoformat(),
                    "start_time": moscow_start_time.replace(tzinfo=None).isoformat() if moscow_start_time else None,
                    "end_time": moscow_end_time.replace(tzinfo=None).isoformat() if moscow_end_time else None,
                    "status": match.status.value,
                    "price": float(match.price),  # Добавляем цену матча
                    "venue": {
                        "name": venue.name if venue else "Не указана",
                        "address": venue.address if venue else ""
                    }
                } if match else None
            }
            registrations_data.append(registration_data)
        
        # Добавляем отладочный вывод
        api_logger.info(f"Found {len(registrations)} registrations for user {user.id} (telegram_id: {telegram_id})")
        
        return registrations_data
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        api_logger.error(f"Error fetching user registrations: {str(e)}\n{error_trace}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch registrations"
        )


@router.get("/users/{telegram_id}/stats", response_model=UserStatsResponse)
async def get_user_stats(
    telegram_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get user statistics"""
    try:
        from services.user_service import UserService
        
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            api_logger.warning(f"User with telegram_id {telegram_id} not found when fetching stats")
            raise HTTPException(
                status_code=404,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        stmt = select(UserStats).where(UserStats.user_id == user.id)
        result = await db.execute(stmt)
        stats = result.scalar_one_or_none()
        
        if not stats:
            # Create default stats if not exist
            stats = UserStats(user_id=user.id)
            db.add(stats)
            await db.commit()
            await db.refresh(stats)
        
        return UserStatsResponse.from_orm(stats)
    except Exception as e:
        api_logger.error(f"Error fetching user stats: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch user statistics"
        )


@router.post("/reserve-to-main/{match_id}")
async def move_from_reserve_to_main(
    match_id: int,
    telegram_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Move user from reserve to main list when spot becomes available"""
    try:
        from services.user_service import UserService
        
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            raise HTTPException(
                status_code=404,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        registration_service = RegistrationService(db)
        
        success = await registration_service.move_from_reserve(
            match_id=match_id,
            user_id=user.id
        )
        
        if not success:
            raise HTTPException(
                status_code=400,
                detail="Cannot move to main list (no space available or user not in reserve)"
            )
        
        return {"message": "Moved to main list successfully"}
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error moving from reserve: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to move from reserve"
        )


@router.get("/faq")
async def get_faq():
    """Get FAQ and rules information"""
    # Получаем username админа из переменных окружения
    import os
    admin_username = os.getenv('TELEGRAM_ADMIN_USERNAME', 'nikitaborodinru')
    
    faq_data = {
        "sections": [
            {
                "title": "Можно прийти, если я один?",
                "content": [
                    "Конечно! Именно для этого всё и создавалось. Мы собрались здесь, потому что любим и хотим играть в футбол!"
                ]
            },
            {
                "title": "Как записаться на игру",
                "content": [
                    "1. Выбери подходящий матч из списка",
                    "2. Нажми кнопку «Записаться»",
                    "3. Если есть свободные места - перейди к оплате (у тебя есть 30 минут)",
                    "4. После оплаты обязательно вернись в бот и нажми кнопку «🔍 Проверить оплату»",
                    "5. Если ты видишь такое же окно - всё ок, ты в игре!",
                    "",
                    "Если появилось другое окно или что-то пошло не так - напиши администратору @" + admin_username,
                    "",
                    "Если мест нет - ты попадёшь в резерв. Если кто-то не сможет прийти, мы обязательно напишем!"
                ]
            },
            {
                "title": "Какие площадки и удобства",
                "content": [
                    "Мы стараемся играть на разных площадках, поэтому вся информация (адрес, какое покрытие, есть ли душевые и парковка) находится прямо в карточке матча"
                ]
            },
            {
                "title": "Правила игры на матчах",
                "content": [
                    "• 1 час — 5х5, берём по +1 для смены в каждую команду (играем по 5 минут)",
                    "• 1,5 часа — 5х5 в 3 команды, играем каждый с каждым по круговой системе (по 5 минут)",
                    "",
                    "Мы не профессионалы, играем просто потому, что любим футбол. Без агрессии и травм, никаких медалей в конце не будет — главное, спокойствие и уважение 😊"
                ]
            },
            {
                "title": "Чего нельзя делать в матче",
                "content": [
                    "• Любое умышленное касание рукой игрока на любом участке поля (кроме вратаря в штрафной) - пенальти",
                    "• Любой подкат (даже профессиональный, преграждающий мяч или если мяч летит в пустые ворота и т.п.) - пенальти"
                ]
            },
            {
                "title": "Что нужно взять с собой?",
                "content": [
                    "Одежду для игры, подходящую обувь (если покрытие — паркет или твёрдая резина, шиповки запрещены) и желание играть. Обо всём остальном позаботимся мы!"
                ]
            },
            {
                "title": "Как оформить возврат за игру",
                "content": [
                    "Отмена бронирования возможна за 10 часов до начала игры. Помни, что мы все хотим поиграть, поэтому планируй все свои дела заранее. Если произошёл форс-мажор и ты не сможешь прийти – напиши администратору @" + admin_username
                ]
            },
            {
                "title": "В память о Василии Уткине",
                "content": [
                    "«Вы думали, мы тут в футбол играем? А мы тут жизнь живём!» © Василий Уткин"
                ]
            }
        ],
        "contact_info": {
            "title": "Остались вопросы? Пишите!",
            "description": "Если у вас есть вопросы, нажмите кнопку ниже для связи с администратором"
        }
    }
    
    return faq_data


@router.post("/questions")
async def ask_question(
    request_data: dict,
    db: AsyncSession = Depends(get_db)
):
    """Submit a question to administrators"""
    try:
        from database import Question
        from services.user_service import UserService
        
        telegram_id = request_data.get("user_id")  # На самом деле это telegram_id
        question_text = request_data.get("question_text")
        
        if not telegram_id:
            raise HTTPException(
                status_code=400,
                detail="user_id (telegram_id) is required"
            )
        
        if not question_text or not question_text.strip():
            raise HTTPException(
                status_code=400,
                detail="Question text cannot be empty"
            )
        
        # Получаем пользователя по telegram_id
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            api_logger.warning(f"User with telegram_id {telegram_id} not found when submitting question")
            raise HTTPException(
                status_code=404,
                detail=f"User with telegram_id {telegram_id} not found"
            )
        
        question = Question(
            user_id=user.id,
            question_text=question_text.strip()
        )
        
        db.add(question)
        await db.commit()
        
        # Уведомляем админа о новом вопросе
        try:
            from services.notification_service import NotificationService
            from api.common import BotManager
            
            notification_service = NotificationService(db)
            bot = BotManager.get_bot()
            
            admin_message = (
                f"❓ Новый вопрос от пользователя\n\n"
                f"👤 От: {user.first_name}"
                f"{f' (@{user.username})' if user.username else ''}\n"
                f"🆔 ID: {user.telegram_id}\n\n"
                f"💬 Вопрос: {question_text}\n\n"
                f"Ответьте через админ-панель веб-приложения"
            )
            
            await notification_service.send_notification_to_admins(admin_message, bot)
        except Exception as e:
            # Логируем, но не прерываем процесс
            api_logger.error(f"Error sending admin notification for question: {str(e)}")
        
        return {"message": "Question submitted successfully", "question_id": question.id}
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error submitting question: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to submit question"
        )


@router.post("/matches/{match_id}/register", response_model=RegistrationResponse)
async def register_for_match_alt(
    match_id: int,
    registration_data: dict,
    db: AsyncSession = Depends(get_db)
):
    """Alternative endpoint for registering for a match"""
    # Создаем объект RegistrationCreateRequest
    from api.schemas import RegistrationCreateRequest
    
    reg_request = RegistrationCreateRequest(
        match_id=match_id,
        user_id=registration_data.get("user_id"),
        username=registration_data.get("username"),
        first_name=registration_data.get("first_name", "User"),
        last_name=registration_data.get("last_name")
    )
    
    return await register_for_match(reg_request, db)


@router.get("/matches/{match_id}/players")
async def get_match_players(
    match_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get list of registered players for a match (for 'Уже в игре' section)"""
    try:
        registration_service = RegistrationService(db)
        
        # Get main list players
        main_list_players = await registration_service.get_main_list_players(match_id)
        
        # Format player data
        players_data = []
        for registration in main_list_players:
            if registration.user:
                players_data.append({
                    "id": registration.user.id,
                    "name": registration.user.first_name,
                    "username": registration.user.username,
                    "registered_at": registration.registered_at.isoformat(),
                    "payment_status": registration.payment_status.value if registration.payment_status else None
                })
        
        return {
            "players": players_data,
            "total_count": len(players_data),
            "max_players": 12  # This should come from match.max_players
        }
    except Exception as e:
        api_logger.error(f"Error fetching match players: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch match players"
        )


@router.get("/users/{telegram_id}/history")
async def get_user_match_history(
    telegram_id: int,
    limit: int = 5,
    db: AsyncSession = Depends(get_db)
):
    """Get user's match history (last 5 matches as per requirements)"""
    try:
        from database import MatchResult
        from services.user_service import UserService
        
        user_service = UserService(db)
        user = await user_service.get_user_by_telegram_id(telegram_id)
        
        if not user:
            api_logger.warning(f"User with telegram_id {telegram_id} not found when fetching history")
            raise HTTPException(
                status_code=404,
                detail=f"User with telegram_id {telegram_id} not found"
            )
       
        # Get user's completed matches with results
        stmt = (
            select(Registration)
            .options(
                selectinload(Registration.match).selectinload(Match.venue),
                selectinload(Registration.match).selectinload(Match.results)
            )
            .where(
                and_(
                    Registration.user_id == user.id,
                    Registration.type == RegistrationType.main_list
                )
            )
            .join(Match, Registration.match_id == Match.id)
            .where(Match.status == MatchStatus.completed)
            .order_by(Match.start_time.desc())
            .limit(min(limit, 5))  # Limit to 5 as per requirements
        )
        
        result = await db.execute(stmt)
        registrations = result.scalars().all()
        
        history = []
        for registration in registrations:
            match = registration.match
            match_result = match.results
            
            # Determine if user won (simplified logic)
            user_won = None
            if match_result and match_result.winning_team != "draw":
                is_red_team = user.id % 2 == 0
                user_won = (is_red_team and match_result.winning_team == "red") or \
                          (not is_red_team and match_result.winning_team == "green")
            
            history.append({
                "match_id": match.id,
                "date": match.date.isoformat(),
                "start_time": match.start_time.isoformat(),
                "venue_name": match.venue.name if match.venue else "Unknown",
                "result": match_result.winning_team if match_result else None,
                "user_won": user_won,
                "was_mvp": match_result.best_player_id == user.id if match_result else False,
                "best_goal": match_result.best_goal_player_id == user.id if match_result else False,
                "best_save": match_result.best_save_player_id == user.id if match_result else False
            })
        
        return {"history": history}
    except Exception as e:
        api_logger.error(f"Error fetching user match history: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch match history"
        )


@router.post("/users", response_model=UserResponse)
async def create_or_get_user(
    user_data: dict,
    db: AsyncSession = Depends(get_db)
):
    """Create new user or get existing user by telegram_id"""
    try:
        # Извлекаем данные из словаря
        telegram_id = user_data.get("telegram_id")
        username = user_data.get("username")
        first_name = user_data.get("first_name", "Unknown")
        last_name = user_data.get("last_name")
        
        if not telegram_id:
            raise HTTPException(
                status_code=400,
                detail="telegram_id is required"
            )
        
        # Check if user already exists
        stmt = select(User).where(User.telegram_id == telegram_id)
        result = await db.execute(stmt)
        existing_user = result.scalar_one_or_none()
        
        if existing_user:
            # Update user info if needed
            if username and existing_user.username != username:
                existing_user.username = username
            
            # Update full_name if first_name or last_name changed
            new_full_name = f"{first_name} {last_name}".strip() if last_name else first_name
            if new_full_name and existing_user.full_name != new_full_name:
                existing_user.full_name = new_full_name
            
            await db.commit()
            await db.refresh(existing_user)
            return UserResponse.from_orm(existing_user)
        
        # Create new user
        full_name = f"{first_name} {last_name}".strip() if last_name else first_name
        
        new_user = User(
            telegram_id=telegram_id,
            username=username,
            full_name=full_name,
            in_channel=True
        )
        
        db.add(new_user)
        await db.commit()
        await db.refresh(new_user)
        
        # Create user stats
        user_stats = UserStats(user_id=new_user.id)
        db.add(user_stats)
        await db.commit()
        
        return UserResponse.from_orm(new_user)
        
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"Error creating/getting user: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to create or get user"
        )


@router.get("/leaderboard")
async def get_leaderboard(
    limit: int = 10,
    db: AsyncSession = Depends(get_db)
):
    """Get player leaderboard"""
    try:
        from services.stats_service import StatsService
        
        stats_service = StatsService(db)
        leaderboard = await stats_service.get_leaderboard(limit)
        
        return {"leaderboard": leaderboard}
    except Exception as e:
        api_logger.error(f"Error fetching leaderboard: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch leaderboard"
        )


@router.get("/venues")
async def get_venues(
    db: AsyncSession = Depends(get_db)
):
    """Get all active venues"""
    try:
        from database import Venue
        
        stmt = select(Venue).where(Venue.is_active == True)
        result = await db.execute(stmt)
        venues = result.scalars().all()
        
        venues_data = []
        for venue in venues:
            venues_data.append({
                "id": venue.id,
                "name": venue.name,
                "address": venue.address,
                "surface_type": venue.surface_type,
                "has_showers": venue.has_showers,
                "has_drinking_water": venue.has_drinking_water,
                "has_parking": venue.has_parking,
                "contact_phone": venue.contact_phone,
                "notes": venue.notes,
                "image_url": venue.image_url
            })
        
        return {"venues": venues_data}
    except Exception as e:
        api_logger.error(f"Error fetching venues: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch venues"
        )


@router.get("/config/admin")
async def get_admin_config():
    """Get admin configuration for chat"""
    try:
        from config import config
        
        return {
            "admin_username": config.telegram.admin_username,
            "primary_admin_id": config.telegram.all_admin_ids[0] if config.telegram.all_admin_ids else None
        }
    except Exception as e:
        api_logger.error(f"Error fetching admin config: {str(e)}")
        # Fallback
        return {
            "admin_username": None,
            "primary_admin_id": None
        }

@router.get("/check-admin/{telegram_id}")
async def check_admin_status(
    telegram_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Проверить, является ли пользователь администратором"""
    try:
        from config import is_admin_user
        
        is_admin = is_admin_user(telegram_id)
        
        return {
            "is_admin": is_admin,
            "telegram_id": telegram_id
        }
    except Exception as e:
        api_logger.error(f"Error checking admin status: {str(e)}")
        return {
            "is_admin": False,
            "telegram_id": telegram_id
        }


# Убран сложный эндпоинт admin-info - теперь используется простая конфигурация