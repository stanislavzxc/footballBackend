"""
Сервис для фонового мониторинга платежей
Автоматически проверяет статус платежей каждую минуту
"""
import asyncio
from datetime import datetime, timedelta
from typing import Dict, Set, Optional
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload

from database import Registration, PaymentStatus, RegistrationType, AsyncSessionLocal
from services.payment_service import PaymentService
from services.notification_service import NotificationService
from logger import payment_logger


class PaymentMonitorService:
    """Сервис для мониторинга платежей в фоновом режиме"""
    
    def __init__(self):
        self.active_monitors: Dict[int, asyncio.Task] = {}  # registration_id -> task
        self.payment_service = PaymentService(None)  # Будет создавать свои сессии
        
    async def start_payment_monitoring(self, registration_id: int, payment_id: str) -> None:
        """Запускает мониторинг платежа для конкретной регистрации"""
        # Останавливаем предыдущий мониторинг если есть
        await self.stop_payment_monitoring(registration_id)
        
        # Запускаем новый мониторинг
        task = asyncio.create_task(
            self._monitor_payment(registration_id, payment_id)
        )
        self.active_monitors[registration_id] = task
        
        payment_logger.info(f"Started payment monitoring for registration {registration_id}, payment {payment_id}")
    
    async def stop_payment_monitoring(self, registration_id: int) -> None:
        """Останавливает мониторинг платежа"""
        if registration_id in self.active_monitors:
            task = self.active_monitors[registration_id]
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            del self.active_monitors[registration_id]
            payment_logger.info(f"Stopped payment monitoring for registration {registration_id}")
    
    async def _monitor_payment(self, registration_id: int, payment_id: str) -> None:
        """Мониторит платеж в течение 10 минут с проверкой каждую минуту"""
        start_time = datetime.utcnow()
        max_duration = timedelta(minutes=10)  # ЮКасса дает 10 минут на оплату
        check_interval = 60  # Проверяем каждую минуту
        
        payment_logger.info(f"Starting payment monitoring for registration {registration_id}, payment {payment_id}")
        
        try:
            check_count = 0
            while datetime.utcnow() - start_time < max_duration:
                check_count += 1
                payment_logger.info(f"Payment check #{check_count} for {payment_id}")
                
                # Проверяем статус платежа
                payment_status = await self.payment_service.check_payment_status(payment_id)
                payment_logger.info(f"Payment {payment_id} status: {payment_status}")
                
                if payment_status == 'succeeded':
                    # Платеж успешен - обновляем регистрацию
                    payment_logger.info(f"Payment {payment_id} succeeded! Updating registration {registration_id}")
                    await self._handle_successful_payment(registration_id, payment_id)
                    return
                elif payment_status == 'canceled':
                    # Платеж отменен
                    payment_logger.info(f"Payment {payment_id} canceled")
                    await self._handle_failed_payment(registration_id, payment_id, 'canceled')
                    return
                
                # Ждем минуту до следующей проверки
                payment_logger.info(f"Payment {payment_id} still pending, waiting {check_interval} seconds...")
                await asyncio.sleep(check_interval)
            
            # Время истекло - создаем новый платеж
            payment_logger.info(f"Payment {payment_id} monitoring timeout (10 minutes)")
            await self._handle_payment_timeout(registration_id, payment_id)
            
        except asyncio.CancelledError:
            payment_logger.info(f"Payment monitoring cancelled for registration {registration_id}")
            raise
        except Exception as e:
            payment_logger.error(f"Error monitoring payment {payment_id}: {e}")
            await self._handle_failed_payment(registration_id, payment_id, 'error')
    
    async def _handle_successful_payment(self, registration_id: int, payment_id: str) -> None:
        """Обрабатывает успешный платеж"""
        async with AsyncSessionLocal() as session:
            try:
                # Обновляем статус регистрации
                stmt = select(Registration).where(Registration.id == registration_id)
                result = await session.execute(stmt)
                registration = result.scalar_one_or_none()
                
                if registration:
                    registration.payment_status = PaymentStatus.PAID
                    registration.payment_id = payment_id
                    # Устанавливаем payment_amount для корректного создания запросов на возврат
                    if not registration.payment_amount and payment_info.get('amount'):
                        registration.payment_amount = float(payment_info['amount']['value'])
                    await session.commit()
                    
                    payment_logger.info(f"Payment successful for registration {registration_id}")
                    
                    # Отправляем уведомление пользователю
                    await self._send_payment_notification(
                        registration, 
                        "success", 
                        "✅ Оплата прошла успешно! Вы записаны на матч."
                    )
                
            except Exception as e:
                payment_logger.error(f"Error handling successful payment: {e}")
                await session.rollback()
    
    async def _handle_failed_payment(self, registration_id: int, payment_id: str, reason: str) -> None:
        """Обрабатывает неуспешный платеж"""
        async with AsyncSessionLocal() as session:
            try:
                stmt = select(Registration).where(Registration.id == registration_id)
                result = await session.execute(stmt)
                registration = result.scalar_one_or_none()
                
                if registration:
                    # Проверяем, не прошло ли 30 минут
                    time_since_registration = datetime.utcnow() - registration.registered_at
                    if time_since_registration >= timedelta(minutes=30):
                        # 30 минут прошло - удаляем регистрацию
                        await session.delete(registration)
                        await session.commit()
                        
                        await self._send_payment_notification(
                            registration,
                            "expired",
                            "⏰ Время оплаты истекло (30 минут). Ваша запись отменена. Запишитесь заново если хотите участвовать."
                        )
                        payment_logger.info(f"Deleted expired registration {registration_id} after failed payment")
                    else:
                        # 30 минут еще не прошло - ставим статус failed, пользователь может попробовать еще раз
                        registration.payment_status = PaymentStatus.FAILED
                        registration.payment_id = None  # Сбрасываем payment_id для нового платежа
                        await session.commit()
                        
                        payment_logger.info(f"Payment failed for registration {registration_id}: {reason}")
                        
                        # Отправляем уведомление пользователю
                        await self._send_payment_notification(
                            registration,
                            "failed",
                            "❌ Оплата не прошла. Попробуйте еще раз - у вас еще есть время!"
                        )
                
            except Exception as e:
                payment_logger.error(f"Error handling failed payment: {e}")
                await session.rollback()
    
    async def _handle_payment_timeout(self, registration_id: int, old_payment_id: str) -> None:
        """Обрабатывает истечение времени платежа в ЮКассе (10 минут)"""
        async with AsyncSessionLocal() as session:
            try:
                # Получаем регистрацию
                stmt = (
                    select(Registration)
                    .options(selectinload(Registration.match))
                    .where(Registration.id == registration_id)
                )
                result = await session.execute(stmt)
                registration = result.scalar_one_or_none()
                
                if not registration:
                    return
                
                # Проверяем, не прошло ли уже 30 минут с момента регистрации
                time_since_registration = datetime.utcnow() - registration.registered_at
                if time_since_registration >= timedelta(minutes=30):
                    # 30 минут прошло - УДАЛЯЕМ регистрацию полностью
                    await session.delete(registration)
                    await session.commit()
                    
                    await self._send_payment_notification(
                        registration,
                        "expired",
                        "⏰ Время оплаты истекло (30 минут). Ваша запись отменена. Запишитесь заново если хотите участвовать."
                    )
                    
                    payment_logger.info(f"Deleted expired registration {registration_id} (30 min limit)")
                    return
                
                # 30 минут еще не прошло - создаем новый платеж
                from config import config
                return_url = f"{config.mini_app_url}/match/{registration.match_id}"
                
                new_payment = await self.payment_service.create_payment(
                    registration_id=registration_id,
                    amount=float(registration.match.price),
                    description=f"Оплата участия в матче {registration.match.id}",
                    return_url=return_url
                )
                
                if new_payment and new_payment.get('payment_id'):
                    # Обновляем payment_id в регистрации
                    registration.payment_id = new_payment['payment_id']
                    await session.commit()
                    
                    # Запускаем мониторинг нового платежа
                    await self.start_payment_monitoring(registration_id, new_payment['payment_id'])
                    
                    # Отправляем уведомление с новой ссылкой
                    await self._send_payment_notification(
                        registration,
                        "new_payment",
                        f"⏰ Время предыдущего платежа истекло. Новая ссылка для оплаты: {new_payment.get('confirmation_url')}"
                    )
                    
                    payment_logger.info(f"Created new payment for registration {registration_id}")
                
            except Exception as e:
                payment_logger.error(f"Error handling payment timeout: {e}")
                await session.rollback()
    

    
    async def _send_payment_notification(self, registration: Registration, type: str, message: str) -> None:
        """Отправляет уведомление пользователю"""
        try:
            # Создаем сессию для NotificationService
            async with AsyncSessionLocal() as session:
                notification_service = NotificationService(session)
                
                # Отправляем уведомление
                success = await notification_service.send_notification(
                    user_id=registration.user_id,
                    message=message,
                    notification_type="payment"
                )
                
                if success:
                    payment_logger.info(f"Notification sent to user {registration.user_id}: {message}")
                else:
                    payment_logger.warning(f"Failed to send notification to user {registration.user_id}")
                    
        except Exception as e:
            payment_logger.error(f"Error sending notification: {e}")
    
    async def cleanup_expired_registrations(self) -> None:
        """Очищает просроченные регистрации (запускается периодически)"""
        async with AsyncSessionLocal() as session:
            try:
                # Находим ВСЕ регистрации старше 30 минут с pending статусом
                # Неважно есть ли payment_id или нет - 30 минут это ОБЩИЙ лимит
                cutoff_time = datetime.utcnow() - timedelta(minutes=30)
                
                stmt = select(Registration).where(
                    and_(
                        Registration.payment_status == PaymentStatus.PENDING,
                        Registration.registered_at < cutoff_time
                    )
                )
                result = await session.execute(stmt)
                expired_registrations = result.scalars().all()
                result = await session.execute(stmt)
                expired_registrations = result.scalars().all()
                
                for registration in expired_registrations:
                    # УДАЛЯЕМ регистрацию полностью (как будто её не было)
                    await session.delete(registration)
                    
                    # Останавливаем мониторинг если есть
                    await self.stop_payment_monitoring(registration.id)
                    
                    # Отправляем уведомление
                    await self._send_payment_notification(
                        registration,
                        "expired",
                        "⏰ Время оплаты истекло (30 минут). Ваша запись отменена. Запишитесь заново если хотите участвовать."
                    )
                
                if expired_registrations:
                    await session.commit()
                    payment_logger.info(f"Deleted {len(expired_registrations)} expired registrations")
                
            except Exception as e:
                payment_logger.error(f"Error cleaning up expired registrations: {e}")
                await session.rollback()


# Глобальный экземпляр сервиса
payment_monitor = PaymentMonitorService()