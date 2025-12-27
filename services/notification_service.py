"""
Notification service for sending messages to users through the Telegram bot
"""
from typing import List, Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from aiogram import Bot

from database import User, Match, Notification
from database.models import NotificationStatus
from bot.handlers import handle_notification
from logger import service_logger


class NotificationService:
    """
    Service for sending notifications to users through the Telegram bot
    """
    
    def __init__(self, db_session: AsyncSession):
        """Initialize with database session"""
        self.db_session = db_session
    
    async def send_notification_to_user(self, user: User, message: str, bot: Bot) -> bool:
        """
        Send a notification to a single user
        
        Args:
            user: User to send notification to
            message: Message text
            bot: Bot instance
            
        Returns:
            bool: True if notification was sent successfully, False otherwise
        """
        try:
            return await handle_notification(
                user_telegram_id=user.telegram_id,
                message_text=message,
                bot=bot
            )
        except Exception as e:
            service_logger.error(f"Error sending notification to user {user.telegram_id}: {str(e)}")
            return False
    
    async def send_notification_to_users(
        self, users: List[User], message: str, bot: Bot
    ) -> List[Dict[str, Any]]:
        """
        Send a notification to multiple users
        
        Args:
            users: List of users to send notification to
            message: Message text
            bot: Bot instance
            
        Returns:
            List of dictionaries with results for each user
        """
        results = []
        
        for user in users:
            success = await self.send_notification_to_user(
                user=user,
                message=message,
                bot=bot
            )
            
            results.append({
                "telegram_id": user.telegram_id,
                "username": user.username,
                "success": success
            })
        
        # Log summary
        successful = sum(1 for r in results if r["success"])
        service_logger.info(
            f"Sent notification to {successful}/{len(results)} users"
        )
        
        return results
    
    async def get_user_by_telegram_id(self, telegram_id: int) -> Optional[User]:
        """
        Get a user by their Telegram ID
        
        Args:
            telegram_id: Telegram user ID
            
        Returns:
            User object or None if not found
        """
        result = await self.db_session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()
    
    async def get_users_by_role(self, is_admin: bool) -> List[User]:
        """
        Get all users with a specific role
        
        Args:
            is_admin: True for admin users, False for regular users
            
        Returns:
            List of User objects
        """
        result = await self.db_session.execute(
            select(User).where(User.is_admin == is_admin)
        )
        return result.scalars().all()
    
    async def get_all_users(self) -> List[User]:
        """
        Get all users
        
        Returns:
            List of User objects
        """
        result = await self.db_session.execute(select(User))
        return result.scalars().all()
    
    async def send_notification_to_admins(self, message: str, bot: Bot) -> List[Dict[str, Any]]:
        """
        Send a notification to all admin users
        
        Args:
            message: Message text
            bot: Bot instance
            
        Returns:
            List of dictionaries with results for each user
        """
        admin_users = await self.get_users_by_role(is_admin=True)
        return await self.send_notification_to_users(
            users=admin_users,
            message=message,
            bot=bot
        )
    
    async def send_notification_to_all(self, message: str, bot: Bot) -> List[Dict[str, Any]]:
        """
        Send a notification to all users
        
        Args:
            message: Message text
            bot: Bot instance
            
        Returns:
            List of dictionaries with results for each user
        """
        all_users = await self.get_all_users()
        return await self.send_notification_to_users(
            users=all_users,
            message=message,
            bot=bot
        )
    
    async def send_to_reserve(self, match_id: int, bot: Optional[Bot] = None) -> bool:
        """Send notification to reserve players about available spot"""
        try:
            from services.registration_service import RegistrationService
            from database import Match
            from sqlalchemy.orm import selectinload
            
            registration_service = RegistrationService(self.db_session)
            reserve_players = await registration_service.get_reserve_players(match_id)
            
            if not reserve_players:
                return True
            
            # Get match info for better notification
            stmt = (
                select(Match)
                .options(selectinload(Match.venue))
                .where(Match.id == match_id)
            )
            result = await self.db_session.execute(stmt)
            match = result.scalar_one_or_none()
            
            if not match:
                return False
            
            # Форматируем дату и время
            match_date = match.start_time.strftime('%d %B')
            match_time = match.start_time.strftime('%H:%M')
            end_time = match.end_time.strftime('%H:%M')
            
            message = (
                f"🎉 Освободилось место на матче!\n\n"
                f"📅 {match_date}\n"
                f"⏰ {match_time}-{end_time}\n"
                f"📍 {match.venue.name if match.venue else 'Площадка'}\n"
                f"💰 {match.price} руб.\n\n"
                f"Кто-то отменил бронь! Теперь вы можете перейти из резерва в основной список.\n\n"
                f"⚡ Успейте записаться - места разбирают быстро!"
            )
            
            if bot:
                # Send to all reserve players with inline button
                from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
                from config import config
                
                # Создаем кнопку для быстрой записи
                mini_app_url = config.telegram.mini_app_url or config.telegram.webhook_url
                match_url = f"{mini_app_url}/match/{match_id}"
                
                keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text="⚽ Записаться на матч",
                                web_app=WebAppInfo(url=match_url)
                            )
                        ]
                    ]
                )
                
                # Отправляем уведомления с кнопкой
                results = []
                for reg in reserve_players:
                    if reg.user:
                        try:
                            await bot.send_message(
                                chat_id=reg.user.telegram_id,
                                text=message,
                                reply_markup=keyboard,
                                parse_mode="HTML"
                            )
                            results.append({"success": True, "user_id": reg.user.id})
                        except Exception as e:
                            service_logger.error(f"Failed to send reserve notification to user {reg.user.telegram_id}: {e}")
                            results.append({"success": False, "user_id": reg.user.id, "error": str(e)})
                
                successful = sum(1 for r in results if r["success"])
                service_logger.info(f"Sent reserve notification to {successful}/{len(reserve_players)} players for match {match_id}")
                return successful > 0
            else:
                service_logger.info(f"Would send reserve notification to {len(reserve_players)} players for match {match_id}")
                return True
                
        except Exception as e:
            service_logger.error(f"Error sending reserve notification: {str(e)}")
            return False
    
    async def send_payment_confirmation(self, registration_id: int, bot: Optional[Bot] = None) -> bool:
        """Send payment confirmation to user"""
        try:
            from database import Registration
            from sqlalchemy import select
            from sqlalchemy.orm import selectinload
            
            stmt = (
                select(Registration)
                .options(selectinload(Registration.user), selectinload(Registration.match).selectinload(Match.venue))
                .where(Registration.id == registration_id)
            )
            result = await self.db_session.execute(stmt)
            registration = result.scalar_one_or_none()
            
            if not registration:
                return False
            
            # Конвертируем время в московский часовой пояс для отображения
            from utils.timezone import utc_to_moscow
            moscow_start_time = utc_to_moscow(registration.match.start_time)
            
            message = (
                f"✅ Отлично, ты успешно записался!\n\n"
                f"📅 Матч: {registration.match.date.strftime('%d.%m.%Y')}\n"
                f"⏰ Время: {moscow_start_time.strftime('%H:%M')}\n"
                f"📍 Площадка: {registration.match.venue.name if registration.match.venue else 'Не указана'}\n\n"
                f"Увидимся на поле! ⚽"
            )
            
            if bot and registration.user:
                success = await self.send_notification_to_user(registration.user, message, bot)
                service_logger.info(f"Sent payment confirmation to user {registration.user.telegram_id}: {success}")
                return success
            else:
                service_logger.info(f"Would send payment confirmation to user {registration.user.telegram_id}")
                return True
        except Exception as e:
            service_logger.error(f"Error sending payment confirmation: {str(e)}")
            return False
    
    async def send_moved_to_reserve_notification(self, registration_id: int, reason: str = "payment_timeout", bot: Optional[Bot] = None) -> bool:
        """Send notification when user is moved to reserve"""
        try:
            from database import Registration
            from sqlalchemy import select
            from sqlalchemy.orm import selectinload
            
            stmt = (
                select(Registration)
                .options(selectinload(Registration.user), selectinload(Registration.match).selectinload(Match.venue))
                .where(Registration.id == registration_id)
            )
            result = await self.db_session.execute(stmt)
            registration = result.scalar_one_or_none()
            
            if not registration:
                return False
            
            # Конвертируем время в московский часовой пояс для отображения
            from utils.timezone import utc_to_moscow
            moscow_start_time = utc_to_moscow(registration.match.start_time)
            
            if reason == "payment_timeout":
                message = (
                    f"😞 К сожалению, время оплаты истекло.\n\n"
                    f"📅 Матч: {registration.match.date.strftime('%d.%m.%Y')}\n"
                    f"⏰ Время: {moscow_start_time.strftime('%H:%M')}\n\n"
                    f"Мы добавили тебя в резерв. Если место освободится - обязательно напишем!"
                )
            else:
                message = (
                    f"😞 К сожалению мест не осталось.\n\n"
                    f"📅 Матч: {registration.match.date.strftime('%d.%m.%Y')}\n"
                    f"⏰ Время: {moscow_start_time.strftime('%H:%M')}\n\n"
                    f"Добавили тебя в резерв, если место освободится - обязательно напишем!"
                )
            
            if bot and registration.user:
                success = await self.send_notification_to_user(registration.user, message, bot)
                service_logger.info(f"Sent moved to reserve notification to user {registration.user.telegram_id}: {success}")
                return success
            else:
                service_logger.info(f"Would send moved to reserve notification to user {registration.user.telegram_id}")
                return True
        except Exception as e:
            service_logger.error(f"Error sending moved to reserve notification: {str(e)}")
            return False
    
    async def send_match_results(self, match_id: int, bot: Optional[Bot] = None) -> bool:
        """Send match results to all participants"""
        try:
            from services.registration_service import RegistrationService
            from database import MatchResult
            from sqlalchemy import select
            from sqlalchemy.orm import selectinload
            
            # Get match result
            stmt = (
                select(MatchResult)
                .options(
                    selectinload(MatchResult.match).selectinload(Match.venue),
                    selectinload(MatchResult.best_player),
                    selectinload(MatchResult.best_goal_player),
                    selectinload(MatchResult.best_save_player)
                )
                .where(MatchResult.match_id == match_id)
            )
            result = await self.db_session.execute(stmt)
            match_result = result.scalar_one_or_none()
            
            if not match_result:
                return False
            
            # Get all participants (main list only)
            registration_service = RegistrationService(self.db_session)
            registrations = await registration_service.get_main_list_players(match_id)
            
            # Build result message
            winner_text = {
                'red': 'Красные',
                'green': 'Зеленые',
                'blue': 'Синие',
                'draw': 'Ничья'
            }.get(match_result.winning_team, 'Неизвестно')
            
            message = (
                f"🏆 Результаты матча {match_result.match.date.strftime('%d.%m.%Y')}\n"
                f"📍 {match_result.match.venue.name if match_result.match.venue else 'Площадка не указана'}\n\n"
                f"🥇 Победитель: {winner_text}\n"
            )
            
            # Убираем строку со счетом
            
            message += "\n"
            
            if match_result.best_player:
                message += f"⭐ Лучший игрок: {match_result.best_player.first_name}\n"
            if match_result.best_goal_player:
                message += f"⚽ Лучший гол: {match_result.best_goal_player.first_name}\n"
            if match_result.best_save_player:
                message += f"🥅 Лучший сейв: {match_result.best_save_player.first_name}\n"
            
            message += "\nСпасибо за игру! До встречи на следующем матче! 😉"
            
            if bot:
                # Send to all participants
                users = [reg.user for reg in registrations if reg.user]
                results = await self.send_notification_to_users(users, message, bot)
                successful = sum(1 for r in results if r["success"])
                service_logger.info(f"Sent match results to {successful}/{len(users)} participants for match {match_id}")
                return successful > 0
            else:
                service_logger.info(f"Would send match results to {len(registrations)} participants for match {match_id}")
                return True
        except Exception as e:
            service_logger.error(f"Error sending match results: {str(e)}")
            return False
    
    async def send_custom_notification(self, user_ids: List[int], message: str, bot: Optional[Bot] = None) -> int:
        """Send custom notification to specific users"""
        try:
            # Get users by IDs
            stmt = select(User).where(User.id.in_(user_ids))
            result = await self.db_session.execute(stmt)
            users = result.scalars().all()
            
            if not users:
                return 0
            
            if bot:
                results = await self.send_notification_to_users(users, message, bot)
                successful = sum(1 for r in results if r["success"])
                service_logger.info(f"Sent custom notification to {successful}/{len(users)} users")
                return successful
            else:
                service_logger.info(f"Would send custom notification to {len(users)} users")
                return len(users)
                
        except Exception as e:
            service_logger.error(f"Error sending custom notification: {str(e)}")
            return 0
    
    async def send_notification(
        self, 
        user_id: int, 
        message: str, 
        notification_type: str = "admin"
    ) -> bool:
        """
        Send notification to user and save to database
        
        Args:
            user_id: User ID to send notification to
            message: Message text
            notification_type: Type of notification (admin, payment, match, etc.)
            
        Returns:
            bool: True if notification was sent successfully, False otherwise
        """
        try:
            # Get user
            stmt = select(User).where(User.id == user_id)
            result = await self.db_session.execute(stmt)
            user = result.scalar_one_or_none()
            
            if not user:
                service_logger.error(f"User {user_id} not found")
                return False
            
            # Create notification record
            notification = Notification(
                user_id=user_id,
                message=message,
                notification_type=notification_type,
                status=NotificationStatus.PENDING
            )
            
            self.db_session.add(notification)
            await self.db_session.flush()  # Get the ID
            
            # Try to send via bot
            try:
                from bot.app import get_bot
                bot = get_bot()
                
                if bot and hasattr(bot, 'bot'):
                    success = await self.send_notification_to_user(user, message, bot.bot)
                    
                    if success:
                        notification.status = NotificationStatus.SENT
                        notification.sent_at = notification.created_at
                        service_logger.info(f"Notification sent successfully to user {user_id}")
                    else:
                        notification.status = NotificationStatus.FAILED
                        notification.error_message = "Failed to send via bot"
                        service_logger.error(f"Failed to send notification to user {user_id}")
                else:
                    # Bot not available, mark as failed but don't error
                    notification.status = NotificationStatus.FAILED
                    notification.error_message = "Bot not available"
                    service_logger.warning(f"Bot not available, notification to user {user_id} marked as failed")
                    
            except Exception as bot_error:
                notification.status = NotificationStatus.FAILED
                notification.error_message = str(bot_error)
                service_logger.error(f"Error sending notification via bot to user {user_id}: {str(bot_error)}")
            
            await self.db_session.commit()
            return notification.status == NotificationStatus.SENT
            
        except Exception as e:
            service_logger.error(f"Error in send_notification to user {user_id}: {str(e)}")
            await self.db_session.rollback()
            return False