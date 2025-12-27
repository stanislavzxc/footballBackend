"""
Управление вопросами пользователей - админ API
"""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from database import get_db, User, Question, QuestionStatus
from services.notification_service import NotificationService
from logger import api_logger, log_exception
from api.schemas import (
    QuestionResponse,
    QuestionListResponse,
    QuestionAnswerRequest,
    ErrorResponse
)
from api.common import BotManager, handle_api_errors, APIConstants, NotificationManager
from .auth import verify_admin

router = APIRouter(prefix="/questions", tags=["admin-questions"])


@router.get("", response_model=QuestionListResponse)
async def get_questions(
    skip: int = 0,
    limit: int = 100,
    status_filter: Optional[QuestionStatus] = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить список вопросов пользователей с фильтрацией"""
    api_logger.info(f"Getting questions with status filter: {status_filter}")
    
    try:
        # Строим запрос
        stmt = (
            select(Question)
            .options(selectinload(Question.user))
            .order_by(Question.created_at.desc())
        )
        
        # Применяем фильтр по статусу
        if status_filter:
            stmt = stmt.where(Question.status == status_filter)
        
        # Получаем общее количество
        count_stmt = select(func.count(Question.id))
        if status_filter:
            count_stmt = count_stmt.where(Question.status == status_filter)
        
        total_result = await db.execute(count_stmt)
        total = total_result.scalar()
        
        # Применяем пагинацию
        stmt = stmt.offset(skip).limit(limit)
        
        result = await db.execute(stmt)
        questions = result.scalars().all()
        
        api_logger.info(f"Found {len(questions)} questions (total: {total})")
        
        return QuestionListResponse(
            questions=[QuestionResponse.from_orm(question) for question in questions],
            total=total
        )
        
    except Exception as e:
        log_exception(api_logger, "Error fetching questions", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch questions: {str(e)}"
        )


@router.get("/{question_id}", response_model=QuestionResponse)
async def get_question(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить детали конкретного вопроса"""
    try:
        stmt = (
            select(Question)
            .options(selectinload(Question.user))
            .where(Question.id == question_id)
        )
        result = await db.execute(stmt)
        question = result.scalar_one_or_none()
        
        if not question:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Question not found"
            )
        
        return QuestionResponse.from_orm(question)
        
    except HTTPException:
        raise
    except Exception as e:
        log_exception(api_logger, f"Error fetching question {question_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch question: {str(e)}"
        )


@router.put("/{question_id}/answer", response_model=QuestionResponse)
async def answer_question(
    question_id: int,
    answer_data: QuestionAnswerRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Ответить на вопрос пользователя и отправить ответ"""
    api_logger.info(f"Admin {admin.id} answering question {question_id}")
    
    try:
        # Получаем вопрос
        stmt = (
            select(Question)
            .options(selectinload(Question.user))
            .where(Question.id == question_id)
        )
        result = await db.execute(stmt)
        question = result.scalar_one_or_none()
        
        if not question:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Question not found"
            )
        
        # Обновляем статус вопроса
        question.status = QuestionStatus.ANSWERED
        question.answer_text = answer_data.answer
        
        from datetime import datetime
        question.answered_at = datetime.utcnow()
        
        await db.commit()
        await db.refresh(question)
        
        # Отправляем ответ пользователю
        try:
            answer_message = (
                f"❓ <b>Ответ на ваш вопрос:</b>\n\n"
                f"<i>Вопрос:</i> {question.question_text}\n\n"
                f"<b>Ответ:</b> {answer_data.answer}\n\n"
                f"Если у вас есть дополнительные вопросы, обращайтесь!"
            )
            
            # Используем общий менеджер уведомлений
            notification_manager = NotificationManager(db)
            await notification_manager.send_to_users([question.user_id], answer_message)
                
        except Exception as notif_e:
            # Логируем, но не прерываем процесс
            log_exception(api_logger, f"Error sending question answer notification for question {question_id}", notif_e)
        
        api_logger.info(f"Question {question_id} answered successfully")
        
        return QuestionResponse.from_orm(question)
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error answering question {question_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to answer question: {str(e)}"
        )


@router.post("/{question_id}/close")
async def close_question(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Закрыть вопрос без ответа"""
    api_logger.info(f"Admin {admin.id} closing question {question_id}")
    
    try:
        # Получаем вопрос
        stmt = select(Question).where(Question.id == question_id)
        result = await db.execute(stmt)
        question = result.scalar_one_or_none()
        
        if not question:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Question not found"
            )
        
        # Обновляем статус вопроса
        question.status = QuestionStatus.CLOSED
        
        await db.commit()
        
        api_logger.info(f"Question {question_id} closed successfully")
        
        return {"message": "Question closed successfully", "question_id": question_id}
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error closing question {question_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to close question: {str(e)}"
        )


@router.get("/pending/count")
async def get_pending_questions_count(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить количество ожидающих ответа вопросов"""
    try:
        stmt = select(func.count(Question.id)).where(Question.status == QuestionStatus.PENDING)
        result = await db.execute(stmt)
        count = result.scalar()
        
        return {"pending_count": count}
        
    except Exception as e:
        log_exception(api_logger, "Error getting pending questions count", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get pending questions count: {str(e)}"
        )