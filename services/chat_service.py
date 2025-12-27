"""
Сервис для работы с чатом между пользователями и администраторами
"""
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, desc, func
from sqlalchemy.orm import selectinload

from database import AsyncSessionLocal, User
from database.models import ChatMessage
from services.logging_service import LoggingService
from database.models import LogType, LogLevel
from logger import service_logger, log_exception


class ChatService:
    """Сервис для работы с чатом"""
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.db_session = db_session
    
    def _get_session(self) -> AsyncSession:
        """Get database session"""
        if self.db_session:
            return self.db_session
        return AsyncSessionLocal()
    
    async def send_message(
        self,
        user_id: int,
        message_text: str,
        admin_id: Optional[int] = None,
        is_from_admin: bool = False
    ) -> Optional[ChatMessage]:
        """Отправить сообщение в чат"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Sending chat message from {'admin' if is_from_admin else 'user'} {admin_id or user_id} to user {user_id}")
            
            # Создаем сообщение
            chat_message = ChatMessage(
                user_id=user_id,
                admin_id=admin_id if is_from_admin else None,
                message_text=message_text,
                is_from_admin=is_from_admin,
                read_by_user=not is_from_admin,  # Если от админа, то пользователь еще не читал
                read_by_admin=is_from_admin      # Если от пользователя, то админ еще не читал
            )
            
            session.add(chat_message)
            await session.commit()
            await session.refresh(chat_message)
            
            # Логируем отправку сообщения
            try:
                logging_service = LoggingService(session)
                await logging_service.log_event(
                    log_type=LogType.ADMIN_ACTION if is_from_admin else LogType.SYSTEM,
                    message=f"Отправлено сообщение в чат {'от администратора' if is_from_admin else 'от пользователя'}",
                    user_id=admin_id if is_from_admin else user_id,
                    details=f"User ID: {user_id}, Длина сообщения: {len(message_text)} символов"
                )
            except Exception as log_e:
                service_logger.warning(f"Failed to log chat message: {str(log_e)}")
            
            service_logger.info(f"Chat message created: {chat_message.id}")
            return chat_message
            
        except Exception as e:
            log_exception(service_logger, f"Error sending chat message", e)
            return None
        finally:
            if close_session:
                await session.close()
    
    async def get_chat_history(
        self,
        user_id: int,
        limit: int = 7,
        include_admin_info: bool = False
    ) -> List[Dict[str, Any]]:
        """Получить историю чата пользователя (последние N сообщений)"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Getting chat history for user {user_id}, limit: {limit}")
            
            # Получаем последние сообщения
            stmt = (
                select(ChatMessage)
                .options(
                    selectinload(ChatMessage.user),
                    selectinload(ChatMessage.admin)
                )
                .where(ChatMessage.user_id == user_id)
                .order_by(desc(ChatMessage.created_at))
                .limit(limit)
            )
            
            result = await session.execute(stmt)
            messages = result.scalars().all()
            
            # Переворачиваем список, чтобы старые сообщения были сверху
            messages = list(reversed(messages))
            
            # Форматируем сообщения
            formatted_messages = []
            for message in messages:
                formatted_message = {
                    "id": message.id,
                    "text": message.message_text,
                    "isAdmin": message.is_from_admin,
                    "timestamp": message.created_at.isoformat(),
                    "read_by_user": message.read_by_user,
                    "read_by_admin": message.read_by_admin
                }
                
                # Добавляем информацию об отправителе
                if message.is_from_admin and message.admin:
                    formatted_message["sender_name"] = message.admin.username or "Администратор"
                elif include_admin_info:
                    formatted_message["sender_name"] = message.user.username or message.user.full_name or "Пользователь"
                
                formatted_messages.append(formatted_message)
            
            service_logger.info(f"Retrieved {len(formatted_messages)} chat messages for user {user_id}")
            return formatted_messages
            
        except Exception as e:
            log_exception(service_logger, f"Error getting chat history for user {user_id}", e)
            return []
        finally:
            if close_session:
                await session.close()
    
    async def mark_messages_as_read(
        self,
        user_id: int,
        is_admin_reading: bool = False
    ) -> int:
        """Отметить сообщения как прочитанные"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Marking messages as read for user {user_id}, admin_reading: {is_admin_reading}")
            
            # Получаем непрочитанные сообщения
            if is_admin_reading:
                # Админ читает сообщения от пользователя
                stmt = select(ChatMessage).where(
                    and_(
                        ChatMessage.user_id == user_id,
                        ChatMessage.is_from_admin == False,
                        ChatMessage.read_by_admin == False
                    )
                )
            else:
                # Пользователь читает сообщения от админа
                stmt = select(ChatMessage).where(
                    and_(
                        ChatMessage.user_id == user_id,
                        ChatMessage.is_from_admin == True,
                        ChatMessage.read_by_user == False
                    )
                )
            
            result = await session.execute(stmt)
            messages = result.scalars().all()
            
            # Отмечаем как прочитанные
            count = 0
            for message in messages:
                if is_admin_reading:
                    message.read_by_admin = True
                else:
                    message.read_by_user = True
                count += 1
            
            if count > 0:
                await session.commit()
                service_logger.info(f"Marked {count} messages as read")
            
            return count
            
        except Exception as e:
            log_exception(service_logger, f"Error marking messages as read for user {user_id}", e)
            return 0
        finally:
            if close_session:
                await session.close()
    
    async def get_unread_count(
        self,
        user_id: int,
        for_admin: bool = False
    ) -> int:
        """Получить количество непрочитанных сообщений"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            if for_admin:
                # Количество непрочитанных сообщений от пользователя для админа
                stmt = select(func.count(ChatMessage.id)).where(
                    and_(
                        ChatMessage.user_id == user_id,
                        ChatMessage.is_from_admin == False,
                        ChatMessage.read_by_admin == False
                    )
                )
            else:
                # Количество непрочитанных сообщений от админа для пользователя
                stmt = select(func.count(ChatMessage.id)).where(
                    and_(
                        ChatMessage.user_id == user_id,
                        ChatMessage.is_from_admin == True,
                        ChatMessage.read_by_user == False
                    )
                )
            
            result = await session.execute(stmt)
            count = result.scalar() or 0
            
            return count
            
        except Exception as e:
            log_exception(service_logger, f"Error getting unread count for user {user_id}", e)
            return 0
        finally:
            if close_session:
                await session.close()
    
    async def get_users_with_messages(
        self,
        limit: int = 50,
        only_unread: bool = False
    ) -> List[Dict[str, Any]]:
        """Получить список пользователей с сообщениями для админки"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Getting users with messages, limit: {limit}, only_unread: {only_unread}")
            
            # Получаем пользователей с последними сообщениями
            if only_unread:
                # Только пользователи с непрочитанными сообщениями
                stmt = (
                    select(ChatMessage.user_id, func.max(ChatMessage.created_at).label('last_message_at'))
                    .where(
                        and_(
                            ChatMessage.is_from_admin == False,
                            ChatMessage.read_by_admin == False
                        )
                    )
                    .group_by(ChatMessage.user_id)
                    .order_by(desc('last_message_at'))
                    .limit(limit)
                )
            else:
                # Все пользователи с сообщениями
                stmt = (
                    select(ChatMessage.user_id, func.max(ChatMessage.created_at).label('last_message_at'))
                    .group_by(ChatMessage.user_id)
                    .order_by(desc('last_message_at'))
                    .limit(limit)
                )
            
            result = await session.execute(stmt)
            user_data = result.all()
            
            # Получаем информацию о пользователях и количестве непрочитанных
            users_info = []
            for user_id, last_message_at in user_data:
                # Получаем пользователя
                user_stmt = select(User).where(User.id == user_id)
                user_result = await session.execute(user_stmt)
                user = user_result.scalar_one_or_none()
                
                if not user:
                    continue
                
                # Получаем количество непрочитанных сообщений
                unread_count = await self.get_unread_count(user_id, for_admin=True)
                
                users_info.append({
                    "user_id": user_id,
                    "username": user.username,
                    "full_name": user.full_name,
                    "telegram_id": user.telegram_id,
                    "last_message_at": last_message_at.isoformat(),
                    "unread_count": unread_count
                })
            
            service_logger.info(f"Retrieved {len(users_info)} users with messages")
            return users_info
            
        except Exception as e:
            log_exception(service_logger, f"Error getting users with messages", e)
            return []
        finally:
            if close_session:
                await session.close()
    
    async def delete_old_messages(
        self,
        days_old: int = 30
    ) -> int:
        """Удалить старые сообщения (для очистки базы)"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Deleting messages older than {days_old} days")
            
            cutoff_date = datetime.utcnow() - timedelta(days=days_old)
            
            # Получаем старые сообщения
            stmt = select(ChatMessage).where(ChatMessage.created_at < cutoff_date)
            result = await session.execute(stmt)
            old_messages = result.scalars().all()
            
            # Удаляем
            count = 0
            for message in old_messages:
                await session.delete(message)
                count += 1
            
            if count > 0:
                await session.commit()
                service_logger.info(f"Deleted {count} old chat messages")
            
            return count
            
        except Exception as e:
            log_exception(service_logger, f"Error deleting old messages", e)
            return 0
        finally:
            if close_session:
                await session.close()