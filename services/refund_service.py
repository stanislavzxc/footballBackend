"""
Refund service for handling automatic refunds when users cancel registrations
"""
from typing import Optional, Dict, Any
from decimal import Decimal
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload

from database import Registration, RefundRequest, RefundStatus, PaymentStatus, RegistrationType
from database import AsyncSessionLocal
from services.payment_service import PaymentService
from services.notification_service import NotificationService
from logger import service_logger, log_exception


class RefundService:
    """Service for handling refunds"""
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.db_session = db_session
    
    def _get_session(self) -> AsyncSession:
        """Get database session"""
        if self.db_session:
            return self.db_session
        return AsyncSessionLocal()
    
    async def create_refund_request_direct(
        self,
        user_id: int,
        match_id: int,
        registration_id: int,
        amount: float,
        reason: str = "User cancellation"
    ) -> Optional[RefundRequest]:
        """Create a refund request directly with provided data (for when registration is being deleted)"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Creating direct refund request for user {user_id}, match {match_id}, amount {amount}")
            
            # Check if refund request already exists
            existing_stmt = select(RefundRequest).where(
                and_(
                    RefundRequest.user_id == user_id,
                    RefundRequest.match_id == match_id,
                    RefundRequest.status.in_([RefundStatus.PENDING, RefundStatus.APPROVED])
                )
            )
            existing_result = await session.execute(existing_stmt)
            existing_refund = existing_result.scalar_one_or_none()
            
            if existing_refund:
                service_logger.info(f"Refund request already exists for user {user_id}, match {match_id}: ID {existing_refund.id}")
                return existing_refund
            
            # Create refund request
            refund_request = RefundRequest(
                user_id=user_id,
                match_id=match_id,
                registration_id=registration_id,
                amount=amount,
                reason=reason,
                status=RefundStatus.PENDING
            )
            
            session.add(refund_request)
            await session.commit()
            await session.refresh(refund_request)
            
            service_logger.info(f"Direct refund request created: {refund_request.id} for user {user_id}, amount {amount}")
            
            # All refunds require manual admin approval
            service_logger.info(f"Refund request created and awaiting admin approval: {refund_request.id}")
            
            return refund_request
            
        except Exception as e:
            log_exception(service_logger, f"Error creating direct refund request", e)
            return None
        finally:
            if close_session:
                await session.close()

    async def create_refund_request(
        self,
        registration_id: int,
        reason: str = "User cancellation"
    ) -> Optional[RefundRequest]:
        """Create a refund request for a paid registration"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Creating refund request for registration {registration_id}")
            
            # Get registration with match and user info
            stmt = (
                select(Registration)
                .options(
                    selectinload(Registration.match),
                    selectinload(Registration.user)
                )
                .where(Registration.id == registration_id)
            )
            result = await session.execute(stmt)
            registration = result.scalar_one_or_none()
            
            if not registration:
                service_logger.warning(f"Registration not found: {registration_id}")
                return None
            
            # Check if registration is paid
            if registration.payment_status != PaymentStatus.PAID:
                service_logger.warning(f"Registration {registration_id} is not paid, no refund needed")
                return None
            
            # Check if refund request already exists
            existing_stmt = select(RefundRequest).where(
                and_(
                    RefundRequest.user_id == registration.user_id,
                    RefundRequest.match_id == registration.match_id,
                    RefundRequest.status.in_([RefundStatus.PENDING, RefundStatus.APPROVED])
                )
            )
            existing_result = await session.execute(existing_stmt)
            existing_refund = existing_result.scalar_one_or_none()
            
            if existing_refund:
                service_logger.info(f"Refund request already exists for registration {registration_id}")
                return existing_refund
            
            # Create refund request
            refund_request = RefundRequest(
                user_id=registration.user_id,
                match_id=registration.match_id,
                registration_id=registration_id,
                amount=registration.payment_amount or registration.match.price,
                reason=reason,
                status=RefundStatus.PENDING
            )
            
            session.add(refund_request)
            await session.commit()
            await session.refresh(refund_request)
            
            service_logger.info(f"Refund request created: {refund_request.id} for registration {registration_id}")
            
            # All refunds require manual admin approval
            service_logger.info(f"Refund request created and awaiting admin approval: {refund_request.id}")
            
            return refund_request
            
        except Exception as e:
            log_exception(service_logger, f"Error creating refund request for registration {registration_id}", e)
            return None
        finally:
            if close_session:
                await session.close()
    

    
    async def _process_refund(self, refund_request_id: int, session: AsyncSession):
        """Process the actual refund through YooKassa payment system"""
        try:
            service_logger.info(f"Processing refund {refund_request_id}")
            
            # Get refund request with user info
            stmt = (
                select(RefundRequest)
                .options(selectinload(RefundRequest.user))
                .where(RefundRequest.id == refund_request_id)
            )
            result = await session.execute(stmt)
            refund_request = result.scalar_one_or_none()
            
            if not refund_request:
                service_logger.error(f"Refund request not found: {refund_request_id}")
                return
            
            # Get the original registration to find payment_id
            reg_stmt = select(Registration).where(
                and_(
                    Registration.user_id == refund_request.user_id,
                    Registration.match_id == refund_request.match_id,
                    Registration.payment_status == PaymentStatus.PAID
                )
            )
            reg_result = await session.execute(reg_stmt)
            registration = reg_result.scalar_one_or_none()
            
            if not registration or not registration.payment_id:
                service_logger.warning(f"No payment found for refund {refund_request_id}")
                # Mark as processed with error note
                refund_request.status = RefundStatus.PROCESSED
                refund_request.admin_notes = (refund_request.admin_notes or "") + " | Ошибка: Payment ID не найден"
                refund_request.processed_at = datetime.utcnow()
                await session.commit()
                
                # Log the error
                try:
                    from services.logging_service import LoggingService
                    from database.models import LogType, LogLevel
                    
                    logging_service = LoggingService(session)
                    await logging_service.log_event(
                        log_type=LogType.PAYMENT_REFUND,
                        message="Ошибка возврата: Payment ID не найден",
                        level=LogLevel.ERROR,
                        user_id=refund_request.user_id,
                        match_id=refund_request.match_id,
                        details=f"Refund request ID: {refund_request_id}"
                    )
                except Exception as log_e:
                    service_logger.warning(f"Failed to log refund error: {str(log_e)}")
                
                return
            
            # Create refund through YooKassa API
            try:
                payment_service = PaymentService(session)
                refund_result = await payment_service.create_refund(
                    payment_id=registration.payment_id,
                    amount=float(refund_request.amount),
                    reason=refund_request.reason or "User cancellation"
                )
                
                service_logger.info(f"YooKassa refund created: {refund_result['refund_id']} for request {refund_request_id}")
                
                # Update refund request with YooKassa refund ID
                refund_request.refund_id = refund_result['refund_id']
                refund_request.status = RefundStatus.PROCESSED
                refund_request.processed_at = datetime.utcnow()
                refund_request.admin_notes = (refund_request.admin_notes or "") + f" | YooKassa Refund ID: {refund_result['refund_id']}"
                
                # Update registration payment status
                registration.payment_status = PaymentStatus.REFUNDED
                
                await session.commit()
                
                service_logger.info(f"Refund {refund_request_id} processed successfully through YooKassa")
                
                # Log successful refund
                try:
                    from services.logging_service import LoggingService
                    from database.models import LogType, LogLevel
                    
                    logging_service = LoggingService(session)
                    await logging_service.log_event(
                        log_type=LogType.PAYMENT_REFUND,
                        message="Возврат успешно обработан через YooKassa",
                        level=LogLevel.INFO,
                        user_id=refund_request.user_id,
                        match_id=refund_request.match_id,
                        details=f"Сумма: {refund_request.amount}₽, Refund ID: {refund_result['refund_id']}, Payment ID: {registration.payment_id}"
                    )
                except Exception as log_e:
                    service_logger.warning(f"Failed to log successful refund: {str(log_e)}")
                
                # Send success notification to user
                try:
                    notification_service = NotificationService(session)
                    from api.common import BotManager
                    
                    bot = BotManager.get_bot()
                    
                    # Получаем более точную информацию о сроках возврата
                    payment_service = PaymentService(session)
                    refund_info = await payment_service.check_refund_status(refund_result['refund_id'])
                    
                    timeframe = "3-5 рабочих дней"
                    if refund_info and refund_info.get('expected_timeframe'):
                        timeframe = refund_info['expected_timeframe']
                    
                    refund_message = (
                        f"💰 Возврат средств обработан\n\n"
                        f"Сумма: {refund_request.amount} руб.\n"
                        f"Причина: {refund_request.reason or 'Отмена регистрации'}\n\n"
                        f"⏰ Ожидаемые сроки: {timeframe}\n"
                        f"🆔 ID возврата: {refund_result['refund_id'][:8]}...\n\n"
                        f"💡 Если возврат создан в день платежа, средства могут вернуться в течение нескольких минут."
                    )
                    
                    if refund_request.user:
                        await notification_service.send_notification_to_user(
                            refund_request.user, 
                            refund_message, 
                            bot
                        )
                except Exception as e:
                    log_exception(service_logger, f"Error sending refund success notification for {refund_request_id}", e)
                
            except Exception as refund_error:
                # Handle refund creation error
                service_logger.error(f"Failed to create refund through YooKassa for request {refund_request_id}: {str(refund_error)}")
                
                # Mark refund as failed
                refund_request.status = RefundStatus.REJECTED
                refund_request.admin_notes = (refund_request.admin_notes or "") + f" | Ошибка YooKassa: {str(refund_error)}"
                refund_request.processed_at = datetime.utcnow()
                
                await session.commit()
                
                # Log the error
                try:
                    from services.logging_service import LoggingService
                    from database.models import LogType, LogLevel
                    
                    logging_service = LoggingService(session)
                    await logging_service.log_event(
                        log_type=LogType.PAYMENT_REFUND,
                        message="Ошибка создания возврата в YooKassa",
                        level=LogLevel.ERROR,
                        user_id=refund_request.user_id,
                        match_id=refund_request.match_id,
                        details=f"Refund request ID: {refund_request_id}, Payment ID: {registration.payment_id}, Ошибка: {str(refund_error)}"
                    )
                except Exception as log_e:
                    service_logger.warning(f"Failed to log refund error: {str(log_e)}")
                
                # Send error notification to user
                try:
                    notification_service = NotificationService(session)
                    from api.common import BotManager
                    
                    bot = BotManager.get_bot()
                    
                    error_message = (
                        f"❌ Ошибка при обработке возврата\n\n"
                        f"Сумма: {refund_request.amount} руб.\n"
                        f"К сожалению, произошла техническая ошибка при обработке возврата.\n\n"
                        f"Пожалуйста, обратитесь к администратору для решения вопроса."
                    )
                    
                    if refund_request.user:
                        await notification_service.send_notification_to_user(
                            refund_request.user, 
                            error_message, 
                            bot
                        )
                except Exception as e:
                    log_exception(service_logger, f"Error sending refund error notification for {refund_request_id}", e)
            
        except Exception as e:
            log_exception(service_logger, f"Error processing refund {refund_request_id}", e)
            
            # Try to mark refund as failed
            try:
                stmt = select(RefundRequest).where(RefundRequest.id == refund_request_id)
                result = await session.execute(stmt)
                refund_request = result.scalar_one_or_none()
                
                if refund_request:
                    refund_request.status = RefundStatus.REJECTED
                    refund_request.admin_notes = (refund_request.admin_notes or "") + f" | Системная ошибка: {str(e)}"
                    refund_request.processed_at = datetime.utcnow()
                    await session.commit()
                    
            except Exception as commit_error:
                service_logger.error(f"Failed to mark refund as failed: {str(commit_error)}")
    
    async def approve_refund(
        self,
        refund_request_id: int,
        admin_notes: Optional[str] = None
    ) -> bool:
        """Approve a refund request (admin action)"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Approving refund request {refund_request_id}")
            
            # Get refund request with user
            stmt = (
                select(RefundRequest)
                .options(selectinload(RefundRequest.user))
                .where(RefundRequest.id == refund_request_id)
            )
            result = await session.execute(stmt)
            refund_request = result.scalar_one_or_none()
            
            if not refund_request:
                service_logger.warning(f"Refund request not found: {refund_request_id}")
                return False
            
            if refund_request.status != RefundStatus.PENDING:
                service_logger.warning(f"Refund request {refund_request_id} is not pending")
                return False
            
            # Update status
            refund_request.status = RefundStatus.APPROVED
            refund_request.admin_notes = admin_notes
            refund_request.processed_at = datetime.utcnow()
            
            await session.commit()
            
            # Process the refund
            await self._process_refund(refund_request_id, session)
            
            # Send notification to user about approval
            try:
                await self._notify_user_about_approval(refund_request, session)
            except Exception as e:
                service_logger.error(f"Failed to notify user about refund approval {refund_request_id}: {str(e)}")
                # Don't fail the whole process if notification fails
            
            service_logger.info(f"Refund request {refund_request_id} approved and processed")
            return True
            
        except Exception as e:
            log_exception(service_logger, f"Error approving refund {refund_request_id}", e)
            return False
        finally:
            if close_session:
                await session.close()
    
    async def reject_refund(
        self,
        refund_request_id: int,
        admin_notes: Optional[str] = None
    ) -> bool:
        """Reject a refund request (admin action)"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Rejecting refund request {refund_request_id}")
            
            # Get refund request
            stmt = (
                select(RefundRequest)
                .options(selectinload(RefundRequest.user))
                .where(RefundRequest.id == refund_request_id)
            )
            result = await session.execute(stmt)
            refund_request = result.scalar_one_or_none()
            
            if not refund_request:
                service_logger.warning(f"Refund request not found: {refund_request_id}")
                return False
            
            if refund_request.status != RefundStatus.PENDING:
                service_logger.warning(f"Refund request {refund_request_id} is not pending")
                return False
            
            # Update status
            refund_request.status = RefundStatus.REJECTED
            refund_request.admin_notes = admin_notes
            refund_request.processed_at = datetime.utcnow()
            
            await session.commit()
            
            # Send notification to user
            try:
                notification_service = NotificationService(session)
                from api.common import BotManager
                
                bot = BotManager.get_bot()
                
                rejection_message = (
                    f"❌ Запрос на возврат отклонен\n\n"
                    f"Сумма: {refund_request.amount} руб.\n"
                    f"Причина отклонения: {admin_notes or 'Не указана'}\n\n"
                    f"Если у вас есть вопросы, обратитесь к администратору."
                )
                
                if refund_request.user:
                    await notification_service.send_notification_to_user(
                        refund_request.user, 
                        rejection_message, 
                        bot
                    )
            except Exception as e:
                log_exception(service_logger, f"Error sending refund rejection notification for {refund_request_id}", e)
            
            service_logger.info(f"Refund request {refund_request_id} rejected")
            return True
            
        except Exception as e:
            log_exception(service_logger, f"Error rejecting refund {refund_request_id}", e)
            return False
        finally:
            if close_session:
                await session.close()
    
    async def get_pending_refunds(self) -> list:
        """Get all pending refund requests"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = (
                select(RefundRequest)
                .options(selectinload(RefundRequest.user))
                .where(RefundRequest.status == RefundStatus.PENDING)
                .order_by(RefundRequest.created_at.desc())
            )
            result = await session.execute(stmt)
            refunds = result.scalars().all()
            
            return list(refunds)
            
        except Exception as e:
            log_exception(service_logger, "Error getting pending refunds", e)
            return []
        finally:
            if close_session:
                await session.close()
    
    async def _notify_user_about_approval(self, refund_request: RefundRequest, session: AsyncSession):
        """Notify user about refund approval"""
        try:
            from database import Match
            from sqlalchemy.orm import selectinload
            
            # Get match information
            match_stmt = (
                select(Match)
                .options(selectinload(Match.venue))
                .where(Match.id == refund_request.match_id)
            )
            match_result = await session.execute(match_stmt)
            match = match_result.scalar_one_or_none()
            
            if not match:
                service_logger.warning(f"Cannot send approval notification - match not found for refund {refund_request.id}")
                return
            
            # Format message for user
            venue_name = match.venue.name if match.venue else "Неизвестная площадка"
            match_date = match.start_time.strftime('%d.%m.%Y %H:%M')
            
            user_message = (
                f"✅ Ваш запрос на возврат одобрен!\n\n"
                f"💰 Сумма: {refund_request.amount} руб.\n"
                f"📅 Матч: {match_date}\n"
                f"📍 Площадка: {venue_name}\n\n"
                f"💳 Средства будут возвращены на вашу карту в течение 3-7 рабочих дней.\n\n"
                f"Спасибо за понимание! ⚽"
            )
            
            # Send notification to user
            notification_service = NotificationService(session)
            from api.common import BotManager
            
            bot = BotManager.get_bot()
            if bot and refund_request.user:
                await notification_service.send_notification_to_user(
                    user_telegram_id=refund_request.user.telegram_id,
                    message=user_message,
                    bot=bot
                )
                service_logger.info(f"Approval notification sent to user {refund_request.user.telegram_id} for refund {refund_request.id}")
            else:
                service_logger.warning(f"Bot not available or user not found, cannot send approval notification for refund {refund_request.id}")
                
        except Exception as e:
            service_logger.error(f"Error sending approval notification for refund {refund_request.id}: {str(e)}")
            raise