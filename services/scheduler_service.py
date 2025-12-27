import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional, Set
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload

from database import Registration, PaymentStatus, RegistrationType
from database import AsyncSessionLocal
from services.notification_service import NotificationService


class PaymentTimeoutScheduler:
    """Background task scheduler for payment timeouts"""
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.db_session = db_session
        self.active_timers: Dict[int, asyncio.Task] = {}  # registration_id -> task
        self.notification_service = NotificationService(db_session)
        self.logger = logging.getLogger(__name__)
    
    def _get_session(self) -> AsyncSession:
        """Get database session"""
        if self.db_session:
            return self.db_session
        return AsyncSessionLocal()
    
    async def schedule_payment_timeout(
        self,
        registration_id: int,
        timeout_minutes: int = 30
    ) -> bool:
        """Schedule payment timeout for a registration"""
        try:
            # Cancel existing timer if any
            await self.cancel_payment_timeout(registration_id)
            
            # Create new timeout task
            timeout_task = asyncio.create_task(
                self._handle_payment_timeout_task(registration_id, timeout_minutes)
            )
            
            self.active_timers[registration_id] = timeout_task
            
            # Schedule payment reminder (15 minutes before timeout)
            if timeout_minutes > 15:
                reminder_task = asyncio.create_task(
                    self._handle_payment_reminder_task(registration_id, timeout_minutes - 15)
                )
            
            self.logger.info(f"Scheduled payment timeout for registration {registration_id} in {timeout_minutes} minutes")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to schedule payment timeout for registration {registration_id}: {e}")
            return False
    
    async def cancel_payment_timeout(self, registration_id: int) -> bool:
        """Cancel payment timeout for a registration"""
        try:
            if registration_id in self.active_timers:
                task = self.active_timers[registration_id]
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                
                del self.active_timers[registration_id]
                self.logger.info(f"Cancelled payment timeout for registration {registration_id}")
                return True
            
            return False
            
        except Exception as e:
            self.logger.error(f"Failed to cancel payment timeout for registration {registration_id}: {e}")
            return False
    
    async def _handle_payment_timeout_task(
        self,
        registration_id: int,
        timeout_minutes: int
    ):
        """Handle payment timeout task"""
        try:
            # Wait for timeout period
            await asyncio.sleep(timeout_minutes * 60)
            
            # Process timeout
            await self._process_payment_timeout(registration_id)
            
        except asyncio.CancelledError:
            self.logger.info(f"Payment timeout task cancelled for registration {registration_id}")
            raise
        except Exception as e:
            self.logger.error(f"Error in payment timeout task for registration {registration_id}: {e}")
        finally:
            # Clean up timer reference
            if registration_id in self.active_timers:
                del self.active_timers[registration_id]
    
    async def _handle_payment_reminder_task(
        self,
        registration_id: int,
        delay_minutes: int
    ):
        """Handle payment reminder task"""
        try:
            # Wait for reminder delay
            await asyncio.sleep(delay_minutes * 60)
            
            # Send payment reminder
            await self.notification_service.send_payment_reminder(
                registration_id=registration_id,
                minutes_left=15
            )
            
        except asyncio.CancelledError:
            self.logger.info(f"Payment reminder task cancelled for registration {registration_id}")
            raise
        except Exception as e:
            self.logger.error(f"Error in payment reminder task for registration {registration_id}: {e}")
    
    async def _process_payment_timeout(self, registration_id: int) -> bool:
        """Process payment timeout - move player to reserve"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Get registration with current status
            stmt = (
                select(Registration)
                .options(selectinload(Registration.user))
                .options(selectinload(Registration.match))
                .where(Registration.id == registration_id)
            )
            
            result = await session.execute(stmt)
            registration = result.scalar_one_or_none()
            
            if not registration:
                self.logger.warning(f"Registration {registration_id} not found during timeout processing")
                return False
            
            # Check if payment is still pending
            if registration.payment_status != PaymentStatus.PENDING:
                self.logger.info(f"Registration {registration_id} payment status is {registration.payment_status}, skipping timeout")
                return True  # Payment already processed
            
            # Move to reserve
            registration.payment_status = PaymentStatus.FAILED
            registration.type = RegistrationType.RESERVE
            registration.payment_id = None
            
            await session.commit()
            
            # Send notification to user
            await self.notification_service.send_moved_to_reserve_notification(
                registration_id=registration_id,
                reason="payment_timeout"
            )
            
            # Notify reserve players about potential free spot
            # (This would happen when someone else from reserve moves to main list)
            await self.notification_service.send_to_reserve(
                match_id=registration.match_id,
                available_spots=1
            )
            
            self.logger.info(f"Processed payment timeout for registration {registration_id} - moved to reserve")
            return True
            
        except Exception as e:
            self.logger.error(f"Error processing payment timeout for registration {registration_id}: {e}")
            if not close_session:
                await session.rollback()
            return False
        finally:
            if close_session:
                await session.close()
    
    async def cleanup_expired_payments(self) -> int:
        """Clean up expired payment records and move to reserve"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Find registrations with pending payments older than 30 minutes
            cutoff_time = datetime.utcnow() - timedelta(minutes=30)
            
            stmt = (
                select(Registration)
                .where(
                    and_(
                        Registration.payment_status == PaymentStatus.PENDING,
                        Registration.registered_at < cutoff_time,
                        Registration.type == RegistrationType.MAIN_LIST
                    )
                )
            )
            
            result = await session.execute(stmt)
            expired_registrations = result.scalars().all()
            
            cleanup_count = 0
            for registration in expired_registrations:
                # Move to reserve
                registration.payment_status = PaymentStatus.FAILED
                registration.type = RegistrationType.RESERVE
                registration.payment_id = None
                
                # Send notification
                await self.notification_service.send_moved_to_reserve_notification(
                    registration_id=registration.id,
                    reason="payment_timeout"
                )
                
                cleanup_count += 1
            
            if cleanup_count > 0:
                await session.commit()
                self.logger.info(f"Cleaned up {cleanup_count} expired payment records")
            
            return cleanup_count
            
        except Exception as e:
            self.logger.error(f"Error during payment cleanup: {e}")
            if not close_session:
                await session.rollback()
            return 0
        finally:
            if close_session:
                await session.close()
    
    async def get_active_timers(self) -> Set[int]:
        """Get set of registration IDs with active timers"""
        return set(self.active_timers.keys())
    
    async def shutdown(self):
        """Shutdown scheduler and cancel all active timers"""
        self.logger.info("Shutting down payment timeout scheduler")
        
        # Cancel all active timers
        for registration_id, task in list(self.active_timers.items()):
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        
        self.active_timers.clear()
        self.logger.info("Payment timeout scheduler shutdown complete")
    
    async def start_periodic_cleanup(self, interval_minutes: int = 60):
        """Start periodic cleanup of expired payments"""
        self.logger.info(f"Starting periodic payment cleanup every {interval_minutes} minutes")
        
        while True:
            try:
                await asyncio.sleep(interval_minutes * 60)
                await self.cleanup_expired_payments()
            except asyncio.CancelledError:
                self.logger.info("Periodic cleanup cancelled")
                break
            except Exception as e:
                self.logger.error(f"Error in periodic cleanup: {e}")
                # Continue running despite errors


# Global scheduler instance
_scheduler_instance: Optional[PaymentTimeoutScheduler] = None


def get_scheduler() -> PaymentTimeoutScheduler:
    """Get global scheduler instance"""
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = PaymentTimeoutScheduler()
    return _scheduler_instance


async def initialize_scheduler():
    """Initialize the global scheduler"""
    scheduler = get_scheduler()
    # Start periodic cleanup task
    asyncio.create_task(scheduler.start_periodic_cleanup())
    return scheduler


async def shutdown_scheduler():
    """Shutdown the global scheduler"""
    global _scheduler_instance
    if _scheduler_instance:
        await _scheduler_instance.shutdown()
        _scheduler_instance = None