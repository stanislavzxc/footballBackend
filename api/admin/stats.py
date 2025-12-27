"""
Статистика системы - админ API
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from database import (
    get_db, User, Match, MatchStatus, Registration, 
    RefundRequest, RefundStatus, Question, QuestionStatus
)
from services.stats_service import StatsService
from logger import api_logger, log_exception
from api.schemas import SystemStatsResponse, ErrorResponse
from .auth import verify_admin

router = APIRouter(prefix="/stats", tags=["admin-stats"])


@router.get("", response_model=SystemStatsResponse)
async def get_dashboard_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить статистику для дашборда (алиас для overview)"""
    return await get_system_stats(db, admin)


@router.get("/revenue")
async def get_revenue_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить статистику доходов (алиас для financial)"""
    return await get_financial_stats(db, admin)


@router.get("/overview", response_model=SystemStatsResponse)
async def get_system_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить общую статистику системы"""
    api_logger.info(f"Admin {admin.id} requesting system overview stats")
    
    try:
        # Получаем общие счетчики
        total_users_stmt = select(func.count(User.id))
        total_users_result = await db.execute(total_users_stmt)
        total_users = total_users_result.scalar()
        
        total_matches_stmt = select(func.count(Match.id))
        total_matches_result = await db.execute(total_matches_stmt)
        total_matches = total_matches_result.scalar()
        
        active_matches_stmt = select(func.count(Match.id)).where(Match.status == MatchStatus.open)
        active_matches_result = await db.execute(active_matches_stmt)
        active_matches = active_matches_result.scalar()
        
        completed_matches_stmt = select(func.count(Match.id)).where(Match.status == MatchStatus.completed)
        completed_matches_result = await db.execute(completed_matches_stmt)
        completed_matches = completed_matches_result.scalar()
        
        total_registrations_stmt = select(func.count(Registration.id))
        total_registrations_result = await db.execute(total_registrations_stmt)
        total_registrations = total_registrations_result.scalar()
        
        pending_refunds_stmt = select(func.count(RefundRequest.id)).where(RefundRequest.status == RefundStatus.PENDING)
        pending_refunds_result = await db.execute(pending_refunds_stmt)
        pending_refunds = pending_refunds_result.scalar()
        
        pending_questions_stmt = select(func.count(Question.id)).where(Question.status == QuestionStatus.PENDING)
        pending_questions_result = await db.execute(pending_questions_stmt)
        pending_questions = pending_questions_result.scalar()
        
        stats = SystemStatsResponse(
            total_users=total_users,
            total_matches=total_matches,
            active_matches=active_matches,
            completed_matches=completed_matches,
            total_registrations=total_registrations,
            pending_refunds=pending_refunds,
            pending_questions=pending_questions
        )
        
        api_logger.info(f"System stats retrieved: {total_users} users, {total_matches} matches")
        
        return stats
        
    except Exception as e:
        log_exception(api_logger, "Error fetching system stats", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch system stats: {str(e)}"
        )


@router.get("/users")
async def get_user_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить статистику пользователей"""
    try:
        # Активные пользователи
        active_users_stmt = select(func.count(User.id)).where(User.is_active == True)
        active_users_result = await db.execute(active_users_stmt)
        active_users = active_users_result.scalar()
        
        # Админы
        admin_users_stmt = select(func.count(User.id)).where(User.is_admin == True)
        admin_users_result = await db.execute(admin_users_stmt)
        admin_users = admin_users_result.scalar()
        
        # Пользователи с записями
        users_with_registrations_stmt = select(func.count(func.distinct(Registration.user_id)))
        users_with_registrations_result = await db.execute(users_with_registrations_stmt)
        users_with_registrations = users_with_registrations_result.scalar()
        
        return {
            "active_users": active_users,
            "admin_users": admin_users,
            "users_with_registrations": users_with_registrations
        }
        
    except Exception as e:
        log_exception(api_logger, "Error fetching user stats", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch user stats: {str(e)}"
        )


@router.get("/matches")
async def get_match_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить статистику матчей"""
    try:
        # Статистика по статусам
        from sqlalchemy import case
        
        status_stats_stmt = select(
            func.count(case((Match.status == MatchStatus.open, 1))).label('open'),
            func.count(case((Match.status == MatchStatus.closed, 1))).label('closed'),
            func.count(case((Match.status == MatchStatus.completed, 1))).label('completed'),
            func.count(case((Match.status == MatchStatus.cancelled, 1))).label('cancelled')
        )
        
        status_result = await db.execute(status_stats_stmt)
        status_stats = status_result.first()
        
        # Средняя заполненность матчей
        from database import RegistrationType
        
        avg_registrations_stmt = select(
            func.avg(func.count(Registration.id))
        ).select_from(
            Registration
        ).where(
            Registration.type == RegistrationType.MAIN_LIST
        ).group_by(Registration.match_id)
        
        avg_result = await db.execute(avg_registrations_stmt)
        avg_registrations = avg_result.scalar() or 0
        
        return {
            "by_status": {
                "open": status_stats.open,
                "closed": status_stats.closed,
                "completed": status_stats.completed,
                "cancelled": status_stats.cancelled
            },
            "average_registrations": round(float(avg_registrations), 2)
        }
        
    except Exception as e:
        log_exception(api_logger, "Error fetching match stats", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch match stats: {str(e)}"
        )


@router.get("/registrations")
async def get_registration_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить статистику записей"""
    try:
        from database import RegistrationType, PaymentStatus
        from sqlalchemy import case
        
        # Статистика по типам записей
        type_stats_stmt = select(
            func.count(case((Registration.type == RegistrationType.MAIN_LIST, 1))).label('main_list'),
            func.count(case((Registration.type == RegistrationType.RESERVE, 1))).label('reserve')
        )
        
        type_result = await db.execute(type_stats_stmt)
        type_stats = type_result.first()
        
        # Статистика по статусам оплаты
        payment_stats_stmt = select(
            func.count(case((Registration.payment_status == PaymentStatus.PENDING, 1))).label('pending'),
            func.count(case((Registration.payment_status == PaymentStatus.PAID, 1))).label('paid'),
            func.count(case((Registration.payment_status == PaymentStatus.FAILED, 1))).label('failed'),
            func.count(case((Registration.payment_status == PaymentStatus.REFUNDED, 1))).label('refunded')
        )
        
        payment_result = await db.execute(payment_stats_stmt)
        payment_stats = payment_result.first()
        
        return {
            "by_type": {
                "main_list": type_stats.main_list,
                "reserve": type_stats.reserve
            },
            "by_payment_status": {
                "pending": payment_stats.pending,
                "paid": payment_stats.paid,
                "failed": payment_stats.failed,
                "refunded": payment_stats.refunded
            }
        }
        
    except Exception as e:
        log_exception(api_logger, "Error fetching registration stats", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch registration stats: {str(e)}"
        )


@router.get("/players")
async def get_players_stats(
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить статистику всех игроков"""
    try:
        stats_service = StatsService(db)
        leaderboard = await stats_service.get_leaderboard(limit)
        
        return leaderboard
        
    except Exception as e:
        log_exception(api_logger, "Error fetching players stats", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch players stats: {str(e)}"
        )


@router.get("/leaderboard")
async def get_admin_leaderboard(
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить расширенную таблицу лидеров для админов"""
    try:
        stats_service = StatsService(db)
        leaderboard = await stats_service.get_leaderboard(limit)
        
        return {
            "leaderboard": leaderboard,
            "total_players": len(leaderboard)
        }
        
    except Exception as e:
        log_exception(api_logger, "Error fetching admin leaderboard", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch leaderboard: {str(e)}"
        )


@router.get("/financial")
async def get_financial_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить финансовую статистику"""
    try:
        from database import PaymentStatus
        from sqlalchemy import func, case
        
        # Общая сумма платежей
        total_revenue_stmt = select(
            func.coalesce(func.sum(Registration.payment_amount), 0)
        ).where(Registration.payment_status == PaymentStatus.PAID)
        
        total_revenue_result = await db.execute(total_revenue_stmt)
        total_revenue = total_revenue_result.scalar()
        
        # Сумма возвратов
        total_refunds_stmt = select(
            func.coalesce(func.sum(RefundRequest.amount), 0)
        ).where(RefundRequest.status == RefundStatus.PROCESSED)
        
        total_refunds_result = await db.execute(total_refunds_stmt)
        total_refunds = total_refunds_result.scalar()
        
        # Ожидающие возвраты
        pending_refunds_amount_stmt = select(
            func.coalesce(func.sum(RefundRequest.amount), 0)
        ).where(RefundRequest.status == RefundStatus.PENDING)
        
        pending_refunds_amount_result = await db.execute(pending_refunds_amount_stmt)
        pending_refunds_amount = pending_refunds_amount_result.scalar()
        
        return {
            "total_revenue": float(total_revenue),
            "total_refunds": float(total_refunds),
            "pending_refunds_amount": float(pending_refunds_amount),
            "net_revenue": float(total_revenue - total_refunds)
        }
        
    except Exception as e:
        log_exception(api_logger, "Error fetching financial stats", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch financial stats: {str(e)}"
        )