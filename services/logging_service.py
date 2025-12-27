"""
Сервис для системного логирования
"""
from datetime import datetime
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from sqlalchemy.orm import selectinload

from database.models import SystemLog, LogLevel, LogType, User, Match
from logger import api_logger


class LoggingService:
    """Сервис для работы с системными логами"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def log_event(
        self,
        log_type: LogType,
        message: str,
        level: LogLevel = LogLevel.INFO,
        user_id: Optional[int] = None,
        match_id: Optional[int] = None,
        details: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None
    ) -> SystemLog:
        """Создать запись в системном логе"""
        try:
            log_entry = SystemLog(
                level=level.value,
                log_type=log_type.value,
                message=message,
                details=details,
                user_id=user_id,
                match_id=match_id,
                ip_address=ip_address,
                user_agent=user_agent
            )
            
            self.db.add(log_entry)
            await self.db.commit()
            await self.db.refresh(log_entry)
            
            api_logger.debug(f"System log created: {log_type.value} - {message}")
            return log_entry
            
        except Exception as e:
            await self.db.rollback()
            api_logger.error(f"Error creating system log: {str(e)}")
            raise
    
    async def get_logs(
        self,
        limit: int = 100,
        offset: int = 0,
        log_type: Optional[LogType] = None,
        level: Optional[LogLevel] = None,
        user_id: Optional[int] = None
    ) -> list[SystemLog]:
        """Получить системные логи с фильтрацией"""
        try:
            stmt = (
                select(SystemLog)
                .options(
                    selectinload(SystemLog.user),
                    selectinload(SystemLog.match)
                )
                .order_by(desc(SystemLog.timestamp))
                .limit(limit)
                .offset(offset)
            )
            
            # Применяем фильтры
            if log_type:
                stmt = stmt.where(SystemLog.log_type == log_type.value)
            
            if level:
                stmt = stmt.where(SystemLog.level == level.value)
            
            if user_id:
                stmt = stmt.where(SystemLog.user_id == user_id)
            
            result = await self.db.execute(stmt)
            return result.scalars().all()
            
        except Exception as e:
            api_logger.error(f"Error fetching system logs: {str(e)}")
            raise
    
    async def log_user_registration(self, user_id: int, match_id: int, ip_address: Optional[str] = None):
        """Логировать регистрацию пользователя на матч"""
        await self.log_event(
            log_type=LogType.REGISTRATION,
            message="Пользователь записался на матч",
            user_id=user_id,
            match_id=match_id,
            ip_address=ip_address
        )
    
    async def log_user_cancellation(self, user_id: int, match_id: int, ip_address: Optional[str] = None):
        """Логировать отмену регистрации пользователя"""
        await self.log_event(
            log_type=LogType.CANCELLATION,
            message="Пользователь отменил запись на матч",
            user_id=user_id,
            match_id=match_id,
            ip_address=ip_address
        )
    
    async def log_bot_activation(self, user_id: int, details: Optional[str] = None):
        """Логировать активацию бота пользователем"""
        await self.log_event(
            log_type=LogType.BOT_ACTIVATION,
            message="Пользователь активировал бота",
            user_id=user_id,
            details=details or "Первый запуск"
        )
    
    async def log_notification_sent(self, user_id: int, message: str, success: bool = True):
        """Логировать отправку уведомления"""
        await self.log_event(
            log_type=LogType.NOTIFICATION,
            message=f"Уведомление {'отправлено' if success else 'не отправлено'}",
            level=LogLevel.INFO if success else LogLevel.WARNING,
            user_id=user_id,
            details=message
        )
    
    async def log_admin_action(self, admin_id: int, action: str, details: Optional[str] = None):
        """Логировать действие администратора"""
        await self.log_event(
            log_type=LogType.ADMIN_ACTION,
            message=f"Администратор выполнил действие: {action}",
            user_id=admin_id,
            details=details
        )
    
    async def log_payment_event(self, user_id: int, match_id: int, event: str, details: Optional[str] = None):
        """Логировать событие платежа"""
        await self.log_event(
            log_type=LogType.PAYMENT,
            message=f"Платежное событие: {event}",
            user_id=user_id,
            match_id=match_id,
            details=details
        )
    
    async def log_system_event(self, message: str, level: LogLevel = LogLevel.INFO, details: Optional[str] = None):
        """Логировать системное событие"""
        await self.log_event(
            log_type=LogType.SYSTEM,
            message=message,
            level=level,
            details=details
        )