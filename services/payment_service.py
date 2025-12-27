"""
Сервис для работы с платежами через ЮКассу (без вебхуков)
Все проверки статусов происходят через API polling
"""
import asyncio
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import SQLAlchemyError

from yookassa import Configuration, Payment, Refund
from yookassa.domain.exceptions import BadRequestError, UnauthorizedError, ApiError

from database import Registration, PaymentStatus, RegistrationType, AsyncSessionLocal
from database.models import LogType, LogLevel
from services.logging_service import LoggingService
from exceptions import PaymentError, ResourceNotFoundError, DatabaseError, YookassaAPIError
from logger import payment_logger, log_exception


class PaymentService:
    """Service for handling ЮКасса payment integration"""
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.db_session = db_session
        self._configure_yookassa()
    
    def _configure_yookassa(self):
        """Configure ЮКасса API credentials"""
        from yookassa import Configuration
        from config import get_yookassa_secret_key, get_yookassa_shop_id
        
        # Check if already configured globally
        if Configuration.account_id and Configuration.secret_key:
            payment_logger.info(f"YooKassa already configured with account_id: {Configuration.account_id}")
            return
        
        # Configure if not already set
        secret_key = get_yookassa_secret_key()
        shop_id = get_yookassa_shop_id()
        
        payment_logger.info(f"Configuring YooKassa: secret_key={bool(secret_key)}, shop_id={shop_id}")
        
        if secret_key and shop_id:
            # YooKassa SDK expects account_id and secret_key
            Configuration.account_id = str(shop_id)
            Configuration.secret_key = str(secret_key)
            payment_logger.info(f"YooKassa configured successfully with account_id: {shop_id}")
        else:
            payment_logger.error("YooKassa credentials not configured - payment functionality will be limited")
            raise PaymentError("YooKassa credentials not configured")
            payment_logger.error(f"Secret key present: {bool(secret_key)}, Shop ID: {shop_id}")
            raise PaymentError("YooKassa credentials not configured")
    
    def _get_session(self) -> AsyncSession:
        """Get database session"""
        if self.db_session:
            return self.db_session
        return AsyncSessionLocal()
    
    async def check_payment_status(self, payment_id: str) -> Optional[str]:
        """Проверяет статус платежа в ЮКассе"""
        try:
            payment_logger.info(f"Checking payment status for {payment_id}")
            
            # Используем синхронный вызов в отдельном потоке для безопасности
            import asyncio
            loop = asyncio.get_event_loop()
            payment = await loop.run_in_executor(None, Payment.find_one, payment_id)
            
            if payment:
                payment_logger.info(f"Payment {payment_id} status: {payment.status}")
                return payment.status
            else:
                payment_logger.warning(f"Payment {payment_id} not found in YooKassa")
                return None
        except Exception as e:
            payment_logger.error(f"Error checking payment status {payment_id}: {e}")
            return None
    
    async def create_payment(
        self,
        registration_id: int,
        amount: float,
        description: str,
        return_url: str
    ) -> Optional[Dict[str, Any]]:
        """Create payment in ЮКасса"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Get registration
            try:
                stmt = (
                    select(Registration)
                    .options(selectinload(Registration.match))
                    .options(selectinload(Registration.user))
                    .where(Registration.id == registration_id)
                )
                result = await session.execute(stmt)
                registration = result.scalar_one_or_none()
                
                if not registration:
                    payment_logger.warning(f"Registration not found: {registration_id}")
                    raise ResourceNotFoundError("Registration", str(registration_id))
                
                if registration.type != RegistrationType.MAIN_LIST:
                    payment_logger.warning(f"Registration {registration_id} is not in main list, payment not required")
                    raise PaymentError(f"Payment not required for registration type: {registration.type}")
            
            except SQLAlchemyError as e:
                log_exception(payment_logger, "Database error when fetching registration", e)
                raise DatabaseError(f"Error fetching registration: {str(e)}")
            
            try:
                # Убеждаемся что ЮКасса настроена перед созданием платежа
                self._configure_yookassa()
                
                # Create payment in ЮКасса
                payment_logger.info(f"Creating payment for registration {registration_id}, amount: {amount}")
                
                # Базовые данные платежа
                from datetime import datetime, timedelta
                expires_at = datetime.utcnow() + timedelta(minutes=30)
                
                payment_data = {
                    "amount": {
                        "value": str(amount),
                        "currency": "RUB"
                    },
                    "confirmation": {
                        "type": "redirect",
                        "return_url": return_url
                    },
                    "capture": True,
                    "description": description,
                    "expires_at": expires_at.isoformat() + "Z",  # 30 минут на оплату
                    "metadata": {
                        "registration_id": str(registration_id),
                        "user_id": str(registration.user_id),
                        "match_id": str(registration.match_id)
                    }
                }
                
                # Добавляем чек только если это не тестовый режим
                # В тестовом режиме YooKassa может не требовать чек
                from config import config
                if not config.is_development:
                    payment_data["receipt"] = {
                        "customer": {
                            "email": f"user{registration.user_id}@example.com"
                        },
                        "items": [
                            {
                                "description": description[:128],
                                "quantity": "1.00",
                                "amount": {
                                    "value": str(amount),
                                    "currency": "RUB"
                                },
                                "vat_code": 1,
                                "payment_mode": "full_payment",
                                "payment_subject": "service"
                            }
                        ]
                    }
                
                payment = Payment.create(payment_data)
                
                payment_logger.info(f"Payment created: {payment.id}, status: {payment.status}")
                
                # Log payment creation
                try:
                    logging_service = LoggingService(session)
                    await logging_service.log_payment_event(
                        user_id=registration.user_id,
                        match_id=registration.match_id,
                        event="payment_created",
                        details=f"Payment ID: {payment.id}, Amount: {amount}"
                    )
                except Exception as log_e:
                    payment_logger.warning(f"Failed to log payment creation: {str(log_e)}")
                
                # Update registration with payment_id
                try:
                    registration.payment_id = payment.id
                    registration.payment_status = PaymentStatus.PENDING
                    # Устанавливаем payment_amount для корректного создания запросов на возврат
                    registration.payment_amount = amount
                    
                    await session.commit()
                    
                    return {
                        "payment_id": payment.id,
                        "confirmation_url": payment.confirmation.confirmation_url,
                        "status": payment.status
                    }
                except SQLAlchemyError as e:
                    log_exception(payment_logger, "Database error when updating registration with payment", e)
                    raise DatabaseError(f"Error updating registration with payment: {str(e)}")
                
            except BadRequestError as e:
                log_exception(payment_logger, "Yookassa bad request error", e)
                raise YookassaAPIError(f"Bad request: {str(e)}")
            except UnauthorizedError as e:
                log_exception(payment_logger, "Yookassa unauthorized error", e)
                raise YookassaAPIError(f"Unauthorized: {str(e)}")
            except ApiError as e:
                log_exception(payment_logger, "Yookassa API error", e)
                raise YookassaAPIError(f"API error: {str(e)}")
            except Exception as e:
                log_exception(payment_logger, "Unexpected error during payment creation", e)
                raise PaymentError(f"Unexpected error during payment creation: {str(e)}")
            
        except (PaymentError, ResourceNotFoundError, DatabaseError, YookassaAPIError) as e:
            # Let these exceptions propagate up
            raise
        except Exception as e:
            log_exception(payment_logger, "Unhandled exception in create_payment", e)
            raise PaymentError(f"Unhandled error: {str(e)}")
        finally:
            if close_session:
                await session.close()
    

    
    async def _schedule_payment_timeout(
        self,
        registration_id: int,
        payment_id: str
    ):
        """Schedule payment timeout handling (30 minutes)"""
        # Wait 30 minutes
        await asyncio.sleep(30 * 60)
        
        # Check if payment is still pending
        await self._handle_payment_timeout(registration_id, payment_id)
    
    async def _handle_payment_timeout(
        self,
        registration_id: int,
        payment_id: str
    ):
        """Handle payment timeout - move to reserve"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            payment_logger.info(f"Handling payment timeout for registration {registration_id}, payment {payment_id}")
            
            try:
                # Get registration
                stmt = select(Registration).where(
                    and_(
                        Registration.id == registration_id,
                        Registration.payment_id == payment_id,
                        Registration.payment_status == PaymentStatus.PENDING
                    )
                )
                result = await session.execute(stmt)
                registration = result.scalar_one_or_none()
                
                if not registration:
                    payment_logger.info(f"Payment {payment_id} already processed or registration not found")
                    return  # Payment already processed or registration not found
            except SQLAlchemyError as e:
                log_exception(payment_logger, f"Database error when checking registration {registration_id}", e)
                raise DatabaseError(f"Error checking registration: {str(e)}")
            
            # Check actual payment status from ЮКасса
            try:
                payment_logger.info(f"Checking payment status from Yookassa for payment {payment_id}")
                payment = Payment.find_one(payment_id)
                
                if payment.status == "succeeded":
                    payment_logger.info(f"Payment {payment_id} succeeded, updating status")
                    registration.payment_status = PaymentStatus.PAID
                    # Устанавливаем payment_amount для корректного создания запросов на возврат
                    if not registration.payment_amount:
                        registration.payment_amount = float(payment.amount.value)
                elif payment.status in ["canceled", "failed", "pending"]:
                    payment_logger.info(f"Payment {payment_id} {payment.status}, moving to reserve due to timeout")
                    # Move to reserve due to timeout
                    registration.payment_status = PaymentStatus.FAILED
                    registration.type = RegistrationType.RESERVE
                    registration.payment_id = None
                    
                    # Store match_id for notification
                    match_id = registration.match_id
                
                try:
                    await session.commit()
                    payment_logger.info(f"Registration {registration_id} updated after payment timeout check")
                    
                    # Notify reserve players about available spot
                    if payment.status in ["canceled", "failed", "pending"]:
                        try:
                            from services.notification_service import NotificationService
                            from api.common import BotManager
                            
                            notification_service = NotificationService(session)
                            bot = BotManager.get_bot()
                            
                            await notification_service.send_to_reserve(match_id, bot)
                            payment_logger.info(f"Notified reserve players about free spot for match {match_id}")
                        except Exception as notif_e:
                            payment_logger.warning(f"Failed to notify reserve players: {str(notif_e)}")
                except SQLAlchemyError as e:
                    log_exception(payment_logger, f"Database error when updating registration {registration_id}", e)
                    raise DatabaseError(f"Error updating registration: {str(e)}")
                
            except (BadRequestError, UnauthorizedError, ApiError) as e:
                log_exception(payment_logger, f"Yookassa API error when checking payment {payment_id}", e)
                try:
                    # If we can't check ЮКасса, assume timeout
                    payment_logger.warning(f"Assuming payment {payment_id} timed out due to Yookassa API error")
                    registration.payment_status = PaymentStatus.FAILED
                    registration.type = RegistrationType.RESERVE
                    registration.payment_id = None
                    
                    # Store match_id for notification
                    match_id = registration.match_id
                    
                    await session.commit()
                    payment_logger.info(f"Registration {registration_id} moved to reserve due to payment timeout")
                    
                    # Notify reserve players about available spot
                    try:
                        from services.notification_service import NotificationService
                        from api.common import BotManager
                        
                        notification_service = NotificationService(session)
                        bot = BotManager.get_bot()
                        
                        await notification_service.send_to_reserve(match_id, bot)
                        payment_logger.info(f"Notified reserve players about free spot for match {match_id}")
                    except Exception as notif_e:
                        payment_logger.warning(f"Failed to notify reserve players: {str(notif_e)}")
                except SQLAlchemyError as db_e:
                    log_exception(payment_logger, f"Database error when updating registration {registration_id}", db_e)
                    raise DatabaseError(f"Error updating registration: {str(db_e)}")
            except Exception as e:
                log_exception(payment_logger, f"Unexpected error when checking payment {payment_id}", e)
                try:
                    # If we can't check ЮКасса, assume timeout
                    payment_logger.warning(f"Assuming payment {payment_id} timed out due to unexpected error")
                    registration.payment_status = PaymentStatus.FAILED
                    registration.type = RegistrationType.RESERVE
                    registration.payment_id = None
                    
                    # Store match_id for notification
                    match_id = registration.match_id
                    
                    await session.commit()
                    payment_logger.info(f"Registration {registration_id} moved to reserve due to payment timeout")
                    
                    # Notify reserve players about available spot
                    try:
                        from services.notification_service import NotificationService
                        from api.common import BotManager
                        
                        notification_service = NotificationService(session)
                        bot = BotManager.get_bot()
                        
                        await notification_service.send_to_reserve(match_id, bot)
                        payment_logger.info(f"Notified reserve players about free spot for match {match_id}")
                    except Exception as notif_e:
                        payment_logger.warning(f"Failed to notify reserve players: {str(notif_e)}")
                except SQLAlchemyError as db_e:
                    log_exception(payment_logger, f"Database error when updating registration {registration_id}", db_e)
                    raise DatabaseError(f"Error updating registration: {str(db_e)}")
        except Exception as e:
            log_exception(payment_logger, "Unhandled exception in _handle_payment_timeout", e)
            # We don't re-raise here since this is an async background task
        finally:
            if close_session:
                await session.close()
    
    async def validate_payment_status(
        self,
        payment_id: str
    ) -> Optional[str]:
        """Validate payment status with ЮКасса"""
        try:
            # Убеждаемся что ЮКасса настроена
            self._configure_yookassa()
            
            payment_logger.info(f"Validating payment status for payment {payment_id}")
            payment = Payment.find_one(payment_id)
            payment_logger.info(f"Payment {payment_id} status: {payment.status}")
            return payment.status
        except BadRequestError as e:
            log_exception(payment_logger, f"Yookassa bad request error when validating payment {payment_id}", e)
            return None
        except UnauthorizedError as e:
            log_exception(payment_logger, f"Yookassa unauthorized error when validating payment {payment_id}", e)
            return None
        except ApiError as e:
            log_exception(payment_logger, f"Yookassa API error when validating payment {payment_id}", e)
            return None
        except Exception as e:
            log_exception(payment_logger, f"Unexpected error when validating payment {payment_id}", e)
            return None
    
    async def create_refund_request(
        self,
        registration_id: int,
        reason: str = "User cancellation"
    ) -> bool:
        """Create refund request for paid registration"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            payment_logger.info(f"Creating refund request for registration {registration_id}, reason: {reason}")
            
            try:
                # Get registration
                stmt = select(Registration).where(Registration.id == registration_id)
                result = await session.execute(stmt)
                registration = result.scalar_one_or_none()
                
                if not registration:
                    payment_logger.warning(f"Registration not found: {registration_id}")
                    return False
                
                if registration.payment_status != PaymentStatus.PAID:
                    payment_logger.warning(f"Registration {registration_id} is not paid, cannot create refund request")
                    return False
                
                # Create refund request
                refund_request = RefundRequest(
                    user_id=registration.user_id,
                    match_id=registration.match_id,
                    status=RefundStatus.PENDING,
                    reason=reason
                )
                
                session.add(refund_request)
                await session.commit()
                
                payment_logger.info(f"Refund request created for registration {registration_id}")
                return True
                
            except SQLAlchemyError as e:
                log_exception(payment_logger, f"Database error when creating refund request for registration {registration_id}", e)
                raise DatabaseError(f"Error creating refund request: {str(e)}")
            
        except Exception as e:
            log_exception(payment_logger, "Unhandled exception in create_refund_request", e)
            raise PaymentError(f"Error creating refund request: {str(e)}")
        finally:
            if close_session:
                await session.close()
    

    
    async def get_payment_info(
        self,
        payment_id: str
    ) -> Optional[Dict[str, Any]]:
        """Get payment information from ЮКасса"""
        try:
            # Убеждаемся что ЮКасса настроена
            self._configure_yookassa()
            
            payment_logger.info(f"Getting payment info for payment {payment_id}")
            payment = Payment.find_one(payment_id)
            
            payment_info = {
                "id": payment.id,
                "status": payment.status,
                "amount": payment.amount.value,
                "currency": payment.amount.currency,
                "created_at": payment.created_at,
                "description": payment.description,
                "metadata": payment.metadata
            }
            
            payment_logger.info(f"Retrieved payment info for payment {payment_id}")
            return payment_info
            
        except BadRequestError as e:
            log_exception(payment_logger, f"Yookassa bad request error when getting payment info for {payment_id}", e)
            return None
        except UnauthorizedError as e:
            log_exception(payment_logger, f"Yookassa unauthorized error when getting payment info for {payment_id}", e)
            return None
        except ApiError as e:
            log_exception(payment_logger, f"Yookassa API error when getting payment info for {payment_id}", e)
            return None
        except Exception as e:
            log_exception(payment_logger, f"Unexpected error when getting payment info for {payment_id}", e)
            return None
    
    async def check_and_update_payment_status(
        self,
        registration_id: int
    ) -> Optional[Dict[str, Any]]:
        """Check payment status and update registration if needed"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            payment_logger.info(f"Checking payment status for registration {registration_id}")
            
            # Get registration
            try:
                stmt = select(Registration).where(Registration.id == registration_id)
                result = await session.execute(stmt)
                registration = result.scalar_one_or_none()
                
                if not registration:
                    payment_logger.warning(f"Registration not found: {registration_id}")
                    return None
                
                # Проверка 30 минут теперь делается в registration_service.py
                
                if not registration.payment_id:
                    payment_logger.warning(f"No payment ID for registration {registration_id}")
                    return {"status": "no_payment", "message": "Платеж не найден"}
                
            except SQLAlchemyError as e:
                log_exception(payment_logger, f"Database error when fetching registration {registration_id}", e)
                raise DatabaseError(f"Error fetching registration: {str(e)}")
            
            # Get payment info from ЮКасса
            payment_info = await self.get_payment_info(registration.payment_id)
            
            if not payment_info:
                payment_logger.warning(f"Payment not found in Yookassa: {registration.payment_id}")
                return {"status": "not_found", "message": "Платеж не найден в системе"}
            
            payment_status = payment_info.get('status')
            payment_logger.info(f"Payment {registration.payment_id} status: {payment_status}")
            
            # Update registration status if needed
            try:
                if payment_status == "succeeded" and registration.payment_status != PaymentStatus.PAID:
                    registration.payment_status = PaymentStatus.PAID
                    # Устанавливаем payment_amount для корректного создания запросов на возврат
                    if not registration.payment_amount and payment_info.get('amount'):
                        registration.payment_amount = float(payment_info['amount'])
                    await session.commit()
                    
                    return {
                        "status": "paid",
                        "message": "Платеж успешно обработан!",
                        "updated": True
                    }
                
                elif payment_status in ["canceled", "failed"] and registration.payment_status == PaymentStatus.PENDING:
                    registration.payment_status = PaymentStatus.FAILED
                    registration.payment_id = None  # Сбрасываем payment_id для нового платежа
                    await session.commit()
                    
                    return {
                        "status": "failed",
                        "message": "Платеж не прошел. Попробуйте еще раз - у вас еще есть время!",
                        "updated": True
                    }
                
                elif payment_status == "pending":
                    return {
                        "status": "pending",
                        "message": "Платеж еще обрабатывается. Попробуйте позже.",
                        "updated": False
                    }
                
                elif payment_status == "succeeded":
                    return {
                        "status": "paid",
                        "message": "Платеж уже обработан!",
                        "updated": False
                    }
                
                else:
                    return {
                        "status": payment_status,
                        "message": f"Статус платежа: {payment_status}",
                        "updated": False
                    }
                    
            except SQLAlchemyError as e:
                log_exception(payment_logger, f"Database error when updating registration {registration_id}", e)
                raise DatabaseError(f"Error updating registration: {str(e)}")
            
        except (DatabaseError, YookassaAPIError) as e:
            # Let these exceptions propagate up
            raise
        except Exception as e:
            log_exception(payment_logger, f"Unhandled exception in check_and_update_payment_status for registration {registration_id}", e)
            raise PaymentError(f"Error checking payment status: {str(e)}")
        finally:
            if close_session:
                await session.close()  
  
    async def create_refund(
        self,
        payment_id: str,
        amount: float,
        reason: str = "User cancellation"
    ) -> Dict[str, Any]:
        """Create refund through YooKassa API"""
        try:
            # Убеждаемся что ЮКасса настроена
            self._configure_yookassa()
            
            payment_logger.info(f"Creating refund for payment {payment_id}, amount: {amount}")
            
            # Prepare refund data
            refund_data = {
                "amount": {
                    "value": f"{amount:.2f}",
                    "currency": "RUB"
                },
                "payment_id": payment_id,
                "description": reason[:128]  # YooKassa has 128 char limit
            }
            
            # Create refund in YooKassa
            refund = Refund.create(refund_data)
            
            payment_logger.info(f"Refund created: {refund.id}, status: {refund.status}")
            
            return {
                "refund_id": refund.id,
                "status": refund.status,
                "amount": float(refund.amount.value),
                "created_at": refund.created_at.isoformat() if refund.created_at else None
            }
            
        except BadRequestError as e:
            log_exception(payment_logger, f"YooKassa bad request error when creating refund for payment {payment_id}", e)
            raise YookassaAPIError(f"Bad request: {str(e)}")
        except UnauthorizedError as e:
            log_exception(payment_logger, f"YooKassa unauthorized error when creating refund for payment {payment_id}", e)
            raise YookassaAPIError(f"Unauthorized: {str(e)}")
        except ApiError as e:
            log_exception(payment_logger, f"YooKassa API error when creating refund for payment {payment_id}", e)
            raise YookassaAPIError(f"API error: {str(e)}")
        except Exception as e:
            log_exception(payment_logger, f"Unexpected error when creating refund for payment {payment_id}", e)
            raise PaymentError(f"Unexpected error during refund creation: {str(e)}")
    
    async def get_refund_info(self, refund_id: str) -> Optional[Dict[str, Any]]:
        """Get refund information from YooKassa"""
        try:
            # Убеждаемся что ЮКасса настроена
            self._configure_yookassa()
            
            payment_logger.info(f"Getting refund info for refund {refund_id}")
            refund = Refund.find_one(refund_id)
            
            return {
                "refund_id": refund.id,
                "status": refund.status,
                "amount": float(refund.amount.value),
                "payment_id": refund.payment_id,
                "created_at": refund.created_at.isoformat() if refund.created_at else None,
                "description": refund.description
            }
            
        except BadRequestError as e:
            log_exception(payment_logger, f"YooKassa bad request error when getting refund {refund_id}", e)
            return None
        except UnauthorizedError as e:
            log_exception(payment_logger, f"YooKassa unauthorized error when getting refund {refund_id}", e)
            return None
        except ApiError as e:
            log_exception(payment_logger, f"YooKassa API error when getting refund {refund_id}", e)
            return None
        except Exception as e:
            log_exception(payment_logger, f"Unexpected error when getting refund {refund_id}", e)
            return None    

    async def check_refund_status(self, refund_id: str) -> Optional[Dict[str, Any]]:
        """Check refund status and get processing information"""
        try:
            # Убеждаемся что ЮКасса настроена
            self._configure_yookassa()
            
            payment_logger.info(f"Checking refund status for refund {refund_id}")
            refund = Refund.find_one(refund_id)
            
            # Определяем ожидаемые сроки возврата
            expected_timeframe = self._get_refund_timeframe(refund)
            
            return {
                "refund_id": refund.id,
                "status": refund.status,
                "amount": float(refund.amount.value),
                "payment_id": refund.payment_id,
                "created_at": refund.created_at.isoformat() if refund.created_at else None,
                "description": refund.description,
                "expected_timeframe": expected_timeframe,
                "status_description": self._get_refund_status_description(refund.status)
            }
            
        except BadRequestError as e:
            log_exception(payment_logger, f"YooKassa bad request error when checking refund {refund_id}", e)
            return None
        except UnauthorizedError as e:
            log_exception(payment_logger, f"YooKassa unauthorized error when checking refund {refund_id}", e)
            return None
        except ApiError as e:
            log_exception(payment_logger, f"YooKassa API error when checking refund {refund_id}", e)
            return None
        except Exception as e:
            log_exception(payment_logger, f"Unexpected error when checking refund {refund_id}", e)
            return None
    
    def _get_refund_timeframe(self, refund) -> str:
        """Get expected refund processing timeframe"""
        from datetime import datetime, timedelta
        
        if not refund.created_at:
            return "3-5 рабочих дней"
        
        # Проверяем, создан ли возврат в тот же день что и платеж
        try:
            # Получаем информацию о платеже
            payment = Payment.find_one(refund.payment_id)
            
            if payment and payment.created_at:
                payment_date = payment.created_at.date()
                refund_date = refund.created_at.date()
                
                # Если возврат создан в тот же день
                if payment_date == refund_date:
                    return "Несколько минут (мгновенный возврат)"
                
                # Если в течение 1-2 дней
                days_diff = (refund_date - payment_date).days
                if days_diff <= 2:
                    return "1-3 рабочих дня"
                
        except Exception as e:
            payment_logger.warning(f"Could not determine refund timeframe: {str(e)}")
        
        return "3-5 рабочих дней"
    
    def _get_refund_status_description(self, status: str) -> str:
        """Get human-readable refund status description"""
        status_descriptions = {
            "pending": "Возврат обрабатывается. Средства будут возвращены в ближайшее время.",
            "succeeded": "Возврат успешно обработан. Средства возвращены на вашу карту.",
            "canceled": "Возврат отменен. Обратитесь к администратору за подробностями.",
            "failed": "Возврат не удался. Попробуйте создать новый запрос или обратитесь к поддержке."
        }
        
        return status_descriptions.get(status, f"Статус: {status}")