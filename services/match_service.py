from datetime import datetime, timedelta
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from database import Match, MatchStatus, Venue, MatchResult, AsyncSessionLocal


class MatchService:
    """Service for managing football matches"""
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.db_session = db_session
    
    def _get_session(self) -> AsyncSession:
        """Get database session"""
        if self.db_session:
            return self.db_session
        return AsyncSessionLocal()
    
    def _calculate_max_players(self, start_time: datetime, end_time: datetime) -> int:
        """Calculate max players based on match duration"""
        duration = end_time - start_time
        duration_hours = duration.total_seconds() / 3600
        
        if duration_hours <= 1.0:
            return 12
        elif duration_hours <= 1.5:
            return 15
        else:
            # Default to 15 for longer matches
            return 15
    
    async def create_match(
        self,
        date: datetime,
        start_time: datetime,
        end_time: datetime,
        venue_id: int
    ) -> Match:
        """Create a new match with automatic max_players calculation
        
        Args:
            date: Match date
            start_time: Match start time (should be in UTC naive format for DB storage)
            end_time: Match end time (should be in UTC naive format for DB storage)
            venue_id: Venue ID
        """
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Calculate max_players based on duration
            max_players = self._calculate_max_players(start_time, end_time)
            
            # Create new match (times should already be in UTC naive format)
            match = Match(
                date=date,
                start_time=start_time,
                end_time=end_time,
                venue_id=venue_id,
                max_players=max_players,
                price=0,  # Default price, should be set by admin
                status=MatchStatus.open
            )
            
            session.add(match)
            await session.commit()
            await session.refresh(match)
            
            return match
            
        finally:
            if close_session:
                await session.close()
    
    async def get_upcoming_matches(self) -> List[Match]:
        """Get all upcoming matches (open status and more than 30 minutes before start)"""
        print("🔥 get_upcoming_matches called!")  # Простое логирование
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Используем утилиты для работы с московским временем
            from utils.time_utils import get_moscow_time, moscow_to_utc_naive
            from logger import api_logger
            
            # Получаем текущее московское время
            moscow_now = get_moscow_time()
            
            # Исключаем матчи, которые начинаются менее чем через 30 минут
            moscow_cutoff = moscow_now + timedelta(minutes=30)
            
            # Конвертируем в UTC naive для сравнения с БД (время в БД хранится в UTC)
            cutoff_time = moscow_to_utc_naive(moscow_cutoff)
            
            # Логирование для отладки
            api_logger.info(f"🕐 Timezone debug:")
            api_logger.info(f"   Moscow now: {moscow_now}")
            api_logger.info(f"   Moscow cutoff (+30min): {moscow_cutoff}")
            api_logger.info(f"   UTC cutoff time for DB: {cutoff_time}")
            
            stmt = (
                select(Match)
                .options(
                    selectinload(Match.venue),
                    selectinload(Match.results).selectinload(MatchResult.best_player),
                    selectinload(Match.results).selectinload(MatchResult.best_goal_player),
                    selectinload(Match.results).selectinload(MatchResult.best_save_player)
                )
                .where(
                    Match.start_time > cutoff_time,
                    Match.status == MatchStatus.open
                )
                .order_by(Match.start_time)
            )
            
            result = await session.execute(stmt)
            matches = result.scalars().all()
            
            # Логирование найденных матчей для отладки
            api_logger.info(f"   Found {len(matches)} upcoming matches:")
            for match in matches:
                from utils.time_utils import utc_naive_to_moscow
                # Конвертируем время матча из UTC в московское для отображения
                moscow_match_time = utc_naive_to_moscow(match.start_time)
                time_diff = moscow_match_time - moscow_now
                minutes_diff = time_diff.total_seconds() / 60
                
                api_logger.info(f"     Match {match.id}: {moscow_match_time.strftime('%H:%M')} (in {minutes_diff:.1f} min)")
            
            return list(matches)
            
        finally:
            if close_session:
                await session.close()
    
    async def get_match_by_id(self, match_id: int) -> Optional[Match]:
        """Get match by ID with venue information"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = (
                select(Match)
                .options(
                    selectinload(Match.venue),
                    selectinload(Match.results).selectinload(MatchResult.best_player),
                    selectinload(Match.results).selectinload(MatchResult.best_goal_player),
                    selectinload(Match.results).selectinload(MatchResult.best_save_player)
                )
                .where(Match.id == match_id)
            )
            
            result = await session.execute(stmt)
            match = result.scalar_one_or_none()
            
            return match
            
        finally:
            if close_session:
                await session.close()
    
    async def close_match(self, match_id: int) -> bool:
        """Close a match (set status to closed)"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = select(Match).where(Match.id == match_id)
            result = await session.execute(stmt)
            match = result.scalar_one_or_none()
            
            if not match:
                return False
            
            match.status = MatchStatus.closed
            await session.commit()
            
            return True
            
        finally:
            if close_session:
                await session.close()
    
    async def complete_match(self, match_id: int) -> bool:
        """Complete a match (set status to completed)"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            stmt = select(Match).where(Match.id == match_id)
            result = await session.execute(stmt)
            match = result.scalar_one_or_none()
            
            if not match:
                return False
            
            match.status = MatchStatus.completed
            await session.commit()
            
            return True
            
        finally:
            if close_session:
                await session.close()