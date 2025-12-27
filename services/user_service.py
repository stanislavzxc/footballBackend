"""
User service for managing user data and authentication
"""
from typing import Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from database import User, UserStats, AsyncSessionLocal
from logger import service_logger, log_exception


class UserService:
    """Service for managing users"""
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.db_session = db_session
    
    def _get_session(self) -> AsyncSession:
        """Get database session"""
        if self.db_session:
            return self.db_session
        return AsyncSessionLocal()
    
    async def get_or_create_user_by_telegram_id(
        self,
        telegram_id: int,
        username: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None
    ) -> User:
        """Get existing user or create new one by telegram_id"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            service_logger.info(f"Getting or creating user with telegram_id: {telegram_id}")
            
            # Check if user already exists
            stmt = select(User).where(User.telegram_id == telegram_id)
            result = await session.execute(stmt)
            existing_user = result.scalar_one_or_none()
            
            if existing_user:
                service_logger.info(f"Found existing user: {existing_user.id}")
                
                # Update user info if needed
                updated = False
                if username and existing_user.username != username:
                    existing_user.username = username
                    updated = True
                
                # Update full_name if first_name or last_name changed
                new_full_name = f"{first_name or ''} {last_name or ''}".strip()
                if new_full_name and existing_user.full_name != new_full_name:
                    existing_user.full_name = new_full_name
                    updated = True
                
                if updated:
                    await session.commit()
                    await session.refresh(existing_user)
                
                return existing_user
            
            # Create new user
            service_logger.info(f"Creating new user with telegram_id: {telegram_id}")
            full_name = f"{first_name or ''} {last_name or ''}".strip() or "Unknown"
            
            new_user = User(
                telegram_id=telegram_id,
                username=username,
                full_name=full_name,
                in_channel=True
            )
            
            session.add(new_user)
            await session.commit()
            await session.refresh(new_user)
            
            # Create user stats
            user_stats = UserStats(user_id=new_user.id)
            session.add(user_stats)
            await session.commit()
            
            service_logger.info(f"Created new user: {new_user.id}")
            return new_user
            
        except Exception as e:
            log_exception(service_logger, f"Error getting/creating user with telegram_id {telegram_id}", e)
            raise
        finally:
            if close_session:
                await session.close()
    
    async def get_user_by_telegram_id(self, telegram_id: int) -> Optional[User]:
        """Get user by telegram_id"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = select(User).where(User.telegram_id == telegram_id)
            result = await session.execute(stmt)
            return result.scalar_one_or_none()
        except Exception as e:
            log_exception(service_logger, f"Error getting user by telegram_id {telegram_id}", e)
            return None
        finally:
            if close_session:
                await session.close()
    
    async def get_user_by_id(self, user_id: int) -> Optional[User]:
        """Get user by internal user_id"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = select(User).where(User.id == user_id)
            result = await session.execute(stmt)
            return result.scalar_one_or_none()
        except Exception as e:
            log_exception(service_logger, f"Error getting user by id {user_id}", e)
            return None
        finally:
            if close_session:
                await session.close()
    
    async def convert_telegram_id_to_user_id(self, telegram_id: int) -> Optional[int]:
        """Convert telegram_id to internal user_id"""
        user = await self.get_user_by_telegram_id(telegram_id)
        return user.id if user else None
    
    async def is_admin(self, telegram_id: int) -> bool:
        """Check if user is admin by telegram_id"""
        user = await self.get_user_by_telegram_id(telegram_id)
        return user.is_admin if user else False