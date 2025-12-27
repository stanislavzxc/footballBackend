"""
Планировщик для автоматической проверки статуса платежей
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, Set
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload

from database import Registration, PaymentStatus, RegistrationType, AsyncSessionLocal
from services.payment_service import PaymentService
from services.notification_service import NotificationService
from logger import service_logger


class PaymentScheduler:
    """Планировщик для автоматической проверки платежей"""
    
    def __init__(self):
        self.active_checks: Dict[int, asyncio.Task] = {}  # registration_id -> task
        self.logger = logging.getLogger(__name__)
        self._running = False
    
    async def start(self):
        """Запуск планировщика"""
        if self._running:
            return
        
        self._running = True
        self.logger.info("Payment scheduler started")
        
        # Запускаем основной цикл проверки
        asyncio.create_task(self._main_check_loop())
        
        # Восстанавливаем проверки для существующих pending платежей
        await self._restore_pending_checks()
    
    async def stop(self):
        """Остановка планировщика"""
        self._running = False
        
        # Отменяем все активные задачи
        for task in self.active_checks.values():
            task.cancel()
        
        self.active_checks.clear()
        self.logger.info("Payment scheduler stopped")
    
    async def schedule_payment_check(self, registration_id: int):
        """Запланировать проверку платежа для регистрации"""
        if registration_id in self.active_checks:
            # Отменяем существующую проверку
            self.active_checks[registration_id].cancel()
        
        # Создаем новую задачу проверки
        task = asyncio.create_task(
            self._payment_check_cycle(registration_id)
        )
        self.active_checks[registration_id] = task
        
        self.logger.info(f"Scheduled payment check for registration {registration_id}")
    
    async def cancel_payment_check(self, registration_id: int):
        """Отменить проверку платежа для регистрации"""
        if registration_id in self.active_checks:
            self.active_checks[registration_id].cancel()
            del self.active_checks[registration_id]
            self.logger.info(f"Cancelled payment check for registration {registration_id}")
    
    async def _main_check_loop(self):
        """Основной цикл проверки - каждые 5 минут"""
        while self._running:
            try:
                await self._check_all_pending_payments()
                await asyncio.sleep(300)  # 5 минут
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(f"Error in main check loop: {e}")
                await asyncio.sleep(60)  # При ошибке ждем минуту
    
    async def _payment_check_cycle(self, registration_id: int):
        """Цикл проверки конкретного платежа"""
        try:
            # Проверяем каждые 2 минуты в течение 30 минут
            checks_count = 0
            max_checks = 15  # 30 минут / 2 минуты
            
            while checks_count < max_checks and self._running:
                try:
                    # Проверяем статус платежа
                    updated = await self._check_payment_status(registration_id)
                    
                    if updated:
                        # Платеж обновился, завершаем проверку
                        break
                    
                    checks_count += 1
                    
                    # Ждем 2 минуты до следующей проверки
                    await asyncio.sleep(120)
                    
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    self.logger.error(f"Error checking payment {registration_id}: {e}")
                    await asyncio.sleep(60)
            
            # Убираем из активных проверок
            if registration_id in self.active_checks:
                del self.active_checks[registration_id]
                
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.logger.error(f"Error in payment check cycle for {registration_id}: {e}")
    
    async def _check_payment_status(self, registration_id: int) -> bool:
        """Проверить статус платежа для конкретной регистрации"""
        async with AsyncSessionLocal() as session:
            try:
                # Получаем регистрацию
                stmt = (
                    select(Registration)
                    .options(selectinload(Registration.user))
                    .where(Registration.id == registration_id)
                )
                result = await session.execute(stmt)
                registration = result.scalar_one_or_none()
                
                if not registration:
                    return True  # Регистрация не найдена, завершаем проверку
                
                if registration.payment_status != PaymentStatus.PENDING:
                    return True  # Платеж уже не pending, завершаем проверку
                
                # Проверяем статус через PaymentService
                payment_service = PaymentService(session)
                result = await payment_service.check_and_update_payment_status(registration_id)
                
                if result and result.get("updated"):
                    self.logger.info(f"Payment status updated for registration {registration_id}: {result['status']}")
                    
                    # Отправляем уведомления
                    try:
                        notification_service = NotificationService(session)
                        from api.common import BotManager
                        bot = BotManager.get_bot()
                        
                        if result["status"] == "paid":
                            await notification_service.send_payment_confirmation(registration_id, bot)
                        elif result["status"] == "failed":
                            await notification_service.send_moved_to_reserve_notification(
                                registration_id, "payment_failed", bot
                            )
                            # Уведомляем резерв о свободном месте
                            await notification_service.send_to_reserve(registration.match_id, bot)
                    except Exception as e:
                        self.logger.error(f"Error sending notification: {e}")
                    
                    return True  # Статус обновился
                
                return False  # Статус не изменился
                
            except Exception as e:
                self.logger.error(f"Error checking payment status for {registration_id}: {e}")
                return False
    
    async def _check_all_pending_payments(self):
        """Проверить все pending платежи"""
        async with AsyncSessionLocal() as session:
            try:
                # Получаем все pending платежи
                stmt = select(Registration).where(
                    and_(
                        Registration.payment_status == PaymentStatus.PENDING,
                        Registration.type == RegistrationType.MAIN_LIST
                    )
                )
                result = await session.execute(stmt)
                registrations = result.scalars().all()
                
                self.logger.info(f"Checking {len(registrations)} pending payments")
                
                for registration in registrations:
                    if registration.id not in self.active_checks:
                        # Запускаем проверку для этой регистрации
                        await self.schedule_payment_check(registration.id)
                
            except Exception as e:
                self.logger.error(f"Error checking all pending payments: {e}")
    
    async def _restore_pending_checks(self):
        """Восстановить проверки для существующих pending платежей"""
        async with AsyncSessionLocal() as session:
            try:
                # Получаем все pending платежи
                stmt = select(Registration).where(
                    and_(
                        Registration.payment_status == PaymentStatus.PENDING,
                        Registration.type == RegistrationType.MAIN_LIST
                    )
                )
                result = await session.execute(stmt)
                registrations = result.scalars().all()
                
                self.logger.info(f"Restoring checks for {len(registrations)} pending payments")
                
                for registration in registrations:
                    await self.schedule_payment_check(registration.id)
                
            except Exception as e:
                self.logger.error(f"Error restoring pending checks: {e}")


# Глобальный экземпляр планировщика
payment_scheduler = PaymentScheduler()