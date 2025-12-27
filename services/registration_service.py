from datetime import datetime, timedelta
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func
from sqlalchemy.orm import selectinload

from database import Registration, RegistrationType, PaymentStatus, Match, User, MatchStatus, AsyncSessionLocal
from services.logging_service import LoggingService
from database.models import LogType, LogLevel


class RegistrationService:
    """Service for managing user registrations to matches"""
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.db_session = db_session
    
    def _get_session(self) -> AsyncSession:
        """Get database session"""
        if self.db_session:
            return self.db_session
        return AsyncSessionLocal()
    
    async def register_user(
        self,
        match_id: int,
        user_id: int,
        admin_override: bool = False
    ) -> Optional[Registration]:
        """Register user for a match with main_list/reserve logic"""
        # Добавляем отладочный вывод
        print(f"DEBUG: Registering user {user_id} for match {match_id}")
        
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Check if match exists and is open
            match_stmt = select(Match).where(Match.id == match_id)
            match_result = await session.execute(match_stmt)
            match = match_result.scalar_one_or_none()
            
            if not match or match.status != MatchStatus.open:
                return None
            
            # Check if user is already registered for this match
            existing_stmt = select(Registration).where(
                and_(
                    Registration.match_id == match_id,
                    Registration.user_id == user_id
                )
            )
            existing_result = await session.execute(existing_stmt)
            existing_registration = existing_result.scalar_one_or_none()
            
            if existing_registration:
                # Если пользователь уже в резерве, пытаемся переместить его в основной список
                if existing_registration.type == RegistrationType.reserve:
                    # Проверяем, есть ли места в основном списке
                    main_list_count_stmt = select(func.count(Registration.id)).where(
                        and_(
                            Registration.match_id == match_id,
                            Registration.type == RegistrationType.main_list
                        )
                    )
                    main_list_count_result = await session.execute(main_list_count_stmt)
                    main_list_count = main_list_count_result.scalar()
                    
                    if main_list_count < match.max_players:
                        # Есть место - перемещаем в основной список
                        existing_registration.type = RegistrationType.main_list
                        existing_registration.payment_status = PaymentStatus.PENDING
                        existing_registration.registered_at = datetime.utcnow()  # Обновляем время для 30-минутного лимита
                        
                        await session.commit()
                        await session.refresh(existing_registration)
                        
                        # НЕ создаем платеж автоматически при переводе из резерва
                        # Пользователь должен сам нажать кнопку "Оплатить"
                        
                        return existing_registration
                    else:
                        # Мест нет - остается в резерве
                        return existing_registration
                else:
                    # Пользователь уже в основном списке
                    # Проверяем статус - если failed, позволяем попробовать еще раз
                    if existing_registration.payment_status == PaymentStatus.FAILED:
                        # Сбрасываем статус для новой попытки
                        existing_registration.payment_status = PaymentStatus.PENDING
                        existing_registration.payment_id = None
                        existing_registration.registered_at = datetime.utcnow()  # Обновляем время
                        
                        await session.commit()
                        await session.refresh(existing_registration)
                        
                        return existing_registration
                    else:
                        # Пользователь уже зарегистрирован с другим статусом
                        return existing_registration
            
            # Count current main_list registrations
            main_list_count_stmt = select(func.count(Registration.id)).where(
                and_(
                    Registration.match_id == match_id,
                    Registration.type == RegistrationType.main_list
                )
            )
            main_list_count_result = await session.execute(main_list_count_stmt)
            main_list_count = main_list_count_result.scalar()
            
            # Determine registration type
            if admin_override:
                # Админ может добавить игрока даже если мест нет
                registration_type = RegistrationType.main_list
                payment_status = PaymentStatus.PAID  # Админское добавление считается оплаченным
            elif main_list_count < match.max_players:
                registration_type = RegistrationType.main_list
                payment_status = PaymentStatus.PENDING
            else:
                registration_type = RegistrationType.reserve
                payment_status = None
            
            # Create registration
            try:
                registration = Registration(
                    match_id=match_id,
                    user_id=user_id,
                    type=registration_type,
                    payment_status=payment_status,
                    registered_at=datetime.utcnow()
                )
                
                session.add(registration)
                await session.commit()
                await session.refresh(registration)
                
                # Если попал в основной список - НЕ создаем платеж автоматически
                # Пользователь должен сам нажать кнопку "Оплатить"
                # Платеж создается только в API /payments/create
                
                # Log user registration
                try:
                    logging_service = LoggingService(session)
                    await logging_service.log_user_registration(
                        user_id=user_id,
                        match_id=match_id
                    )
                except Exception as e:
                    print(f"WARNING: Failed to log user registration: {str(e)}")
                
                # Запускаем фоновую проверку на 30 минут как страховку (только для обычных регистраций)
                if registration_type == RegistrationType.main_list and not admin_override:
                    await self._schedule_payment_timeout_check(registration.id)
                
                return registration
            except Exception as e:
                import traceback
                print(f"ERROR in registration: {str(e)}")
                print(traceback.format_exc())
                raise
            
        finally:
            if close_session:
                await session.close()
    
    async def _schedule_payment_timeout_check(self, registration_id: int):
        """Запускает проверку через 30 минут - удаляет регистрацию если платеж не прошел"""
        import asyncio
        
        async def check_and_cleanup():
            await asyncio.sleep(30 * 60)  # 30 минут
            await self._cleanup_unpaid_registration(registration_id)
        
        # Запускаем в фоне
        asyncio.create_task(check_and_cleanup())
    
    async def _cleanup_unpaid_registration(self, registration_id: int):
        """Удаляет регистрацию если через 30 минут платеж так и не прошел"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Получаем регистрацию
            stmt = select(Registration).where(Registration.id == registration_id)
            result = await session.execute(stmt)
            registration = result.scalar_one_or_none()
            
            if not registration:
                return  # Регистрация уже удалена
            
            # Если статус уже PAID в базе - ничего не делаем, пользователь уже получил уведомление
            if registration.payment_status == PaymentStatus.PAID:
                print(f"Registration {registration_id} already paid, no action needed")
                return
            
            # Проверяем актуальный статус платежа в ЮКассе если есть payment_id
            payment_updated = False
            
            if registration.payment_id:
                try:
                    from services.payment_service import PaymentService
                    payment_service = PaymentService(session)
                    
                    # Проверяем статус в ЮКассе
                    yookassa_status = await payment_service.check_payment_status(registration.payment_id)
                    
                    if yookassa_status == "succeeded":
                        # Обновляем статус в базе и отправляем уведомление
                        registration.payment_status = PaymentStatus.PAID
                        await session.commit()
                        payment_updated = True
                        print(f"Updated payment status to PAID for registration {registration_id}")
                        
                        # Отправляем подтверждение пользователю
                        try:
                            from services.notification_service import NotificationService
                            from api.common import BotManager
                            
                            notification_service = NotificationService(session)
                            bot = BotManager.get_bot()
                            
                            message = (
                                "✅ Оплата подтверждена! Вы записаны на матч.\n"
                                "Увидимся на поле! ⚽"
                            )
                            
                            await notification_service.send_notification(
                                user_id=registration.user_id,
                                message=message,
                                notification_type="payment_confirmed"
                            )
                            
                            print(f"Sent payment confirmation for registration {registration_id}")
                            
                        except Exception as e:
                            print(f"Error sending payment confirmation: {str(e)}")
                        
                        return  # Платеж прошел, уведомление отправлено
                        
                except Exception as e:
                    print(f"Error checking payment status in YooKassa: {str(e)}")
            
            # Если дошли до сюда - платеж не прошел, удаляем регистрацию
            
            # Если платеж не прошел (pending, failed, None) - удаляем регистрацию полностью
            print(f"Deleting unpaid registration {registration_id} after 30 minutes timeout")
            
            # Сохраняем данные для уведомления
            user_id = registration.user_id
            match_id = registration.match_id
            
            # Удаляем регистрацию
            await session.delete(registration)
            await session.commit()
            
            # Отправляем уведомление пользователю
            try:
                from services.notification_service import NotificationService
                from api.common import BotManager
                
                notification_service = NotificationService(session)
                bot = BotManager.get_bot()
                
                message = (
                    "⏰ Время оплаты истекло (30 минут). "
                    "Ваша запись отменена. "
                    "Запишитесь заново если хотите участвовать."
                )
                
                await notification_service.send_notification(
                    user_id=user_id,
                    message=message,
                    notification_type="payment_timeout"
                )
                
                # Уведомляем резерв о свободном месте
                await notification_service.send_to_reserve(match_id, bot)
                
            except Exception as e:
                print(f"Error sending timeout notification: {str(e)}")
                
        except Exception as e:
            print(f"Error in cleanup_unpaid_registration: {str(e)}")
        finally:
            if close_session:
                await session.close()
    
    async def cancel_registration(
        self,
        registration_id: int,
        user_id: Optional[int] = None
    ) -> bool:
        """Cancel registration with 10-hour time check and reserve notification"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Get registration with match info
            stmt = (
                select(Registration)
                .options(selectinload(Registration.match))
                .where(Registration.id == registration_id)
            )
            result = await session.execute(stmt)
            registration = result.scalar_one_or_none()
            
            if not registration:
                return False
            
            # Check if cancellation is allowed (more than 10 hours before match)
            now = datetime.utcnow()
            time_until_match = registration.match.start_time - now
            
            if time_until_match.total_seconds() < 10 * 3600:  # 10 hours in seconds
                return False
            
            # Store registration data before deletion
            match_id = registration.match_id
            user_id = registration.user_id
            was_main_list = registration.type == RegistrationType.main_list
            payment_status = registration.payment_status
            # Используем payment_amount если есть, иначе цену матча
            payment_amount = registration.payment_amount if registration.payment_amount else registration.match.price
            
            # Останавливаем мониторинг платежа если он активен
            if was_main_list and payment_status == PaymentStatus.PENDING:
                try:
                    from services.payment_monitor_service import payment_monitor
                    await payment_monitor.stop_payment_monitoring(registration.id)
                except Exception as e:
                    print(f"WARNING: Failed to stop payment monitoring: {str(e)}")
            
            # Delete registration first
            await session.delete(registration)
            await session.commit()
            
            # Log user cancellation
            try:
                logging_service = LoggingService(session)
                await logging_service.log_user_cancellation(
                    user_id=user_id,
                    match_id=match_id
                )
            except Exception as e:
                print(f"WARNING: Failed to log user cancellation: {str(e)}")
            
            # If this was a main list cancellation with SUCCESSFUL payment, create refund request AFTER deletion
            refund_created = False
            
            if was_main_list and payment_status == PaymentStatus.PAID:
                try:
                    from services.refund_service import RefundService
                    
                    refund_service = RefundService(session)
                    refund_request = await refund_service.create_refund_request_direct(
                        user_id=user_id,
                        match_id=match_id,
                        registration_id=None,  # Set to None since registration is deleted
                        amount=payment_amount,
                        reason="User cancellation"
                    )
                    refund_created = refund_request is not None
                    
                    if refund_created:
                        print(f"INFO: Refund request created for user {user_id}, match {match_id}, amount {payment_amount}")
                    
                except Exception as e:
                    print(f"ERROR creating refund request: {str(e)}")
                    import traceback
                    traceback.print_exc()
            
            # Если платеж не был завершен (pending/failed), просто отменяем без возврата
            elif was_main_list and payment_status in [PaymentStatus.PENDING, PaymentStatus.FAILED]:
                print(f"INFO: Cancellation without refund - payment was not completed (status: {payment_status})")
            
            # If this was a main list cancellation, notify reserve
            if was_main_list:
                try:
                    # Отправляем уведомления всем в резерве о том, что место освободилось
                    from services.notification_service import NotificationService
                    from api.common import BotManager
                    
                    notification_service = NotificationService(session)
                    bot = BotManager.get_bot()
                    
                    await notification_service.send_to_reserve(match_id, bot)
                    
                except Exception as e:
                    # Log error but don't fail the cancellation
                    print(f"Error handling cancellation aftermath: {str(e)}")
            
            return True
            
        finally:
            if close_session:
                await session.close()
    
    async def move_from_reserve(
        self,
        match_id: int,
        user_id: int
    ) -> bool:
        """Move user from reserve to main_list if space available"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Get match info
            match_stmt = select(Match).where(Match.id == match_id)
            match_result = await session.execute(match_stmt)
            match = match_result.scalar_one_or_none()
            
            if not match or match.status != MatchStatus.open:
                return False
            
            # Get user's reserve registration
            registration_stmt = select(Registration).where(
                and_(
                    Registration.match_id == match_id,
                    Registration.user_id == user_id,
                    Registration.type == RegistrationType.reserve
                )
            )
            registration_result = await session.execute(registration_stmt)
            registration = registration_result.scalar_one_or_none()
            
            if not registration:
                return False
            
            # Count current main_list registrations
            main_list_count_stmt = select(func.count(Registration.id)).where(
                and_(
                    Registration.match_id == match_id,
                    Registration.type == RegistrationType.main_list
                )
            )
            main_list_count_result = await session.execute(main_list_count_stmt)
            main_list_count = main_list_count_result.scalar()
            
            # Check if space available in main_list
            if main_list_count >= match.max_players:
                return False
            
            # Move to main_list
            registration.type = RegistrationType.main_list
            registration.payment_status = PaymentStatus.PENDING
            
            await session.commit()
            
            return True
            
        finally:
            if close_session:
                await session.close()
    
    async def get_registrations_by_match(
        self,
        match_id: int
    ) -> List[Registration]:
        """Get all registrations for a match"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = (
                select(Registration)
                .options(selectinload(Registration.user))
                .where(Registration.match_id == match_id)
                .order_by(Registration.registered_at)
            )
            
            result = await session.execute(stmt)
            registrations = result.scalars().all()
            
            return list(registrations)
            
        finally:
            if close_session:
                await session.close()
    
    async def get_user_registrations(
        self,
        user_id: int
    ) -> List[Registration]:
        """Get all registrations for a user"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = (
                select(Registration)
                .options(
                    selectinload(Registration.match).selectinload(Match.venue),
                    selectinload(Registration.user)
                )
                .where(Registration.user_id == user_id)
                .order_by(Registration.registered_at.desc())
            )
            
            result = await session.execute(stmt)
            registrations = result.scalars().all()
            
            return list(registrations)
            
        finally:
            if close_session:
                await session.close()
    
    async def get_reserve_players(
        self,
        match_id: int
    ) -> List[Registration]:
        """Get all reserve players for a match"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = (
                select(Registration)
                .options(selectinload(Registration.user))
                .where(
                    and_(
                        Registration.match_id == match_id,
                        Registration.type == RegistrationType.reserve
                    )
                )
                .order_by(Registration.registered_at)
            )
            
            result = await session.execute(stmt)
            registrations = result.scalars().all()
            
            return list(registrations)
            
        finally:
            if close_session:
                await session.close()
    
    async def get_main_list_players(
        self,
        match_id: int
    ) -> List[Registration]:
        """Get all main list players for a match"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = (
                select(Registration)
                .options(selectinload(Registration.user))
                .where(
                    and_(
                        Registration.match_id == match_id,
                        Registration.type == RegistrationType.main_list
                    )
                )
                .order_by(Registration.registered_at)
            )
            
            result = await session.execute(stmt)
            registrations = result.scalars().all()
            
            return list(registrations)
            
        finally:
            if close_session:
                await session.close()