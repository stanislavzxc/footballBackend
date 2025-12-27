from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, and_
from sqlalchemy.orm import selectinload

from database import User, Match, MatchResult, UserStats, Registration, RegistrationType
from database import AsyncSessionLocal


class StatsService:
    """Service for managing player statistics"""
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.db_session = db_session
    
    def _get_session(self) -> AsyncSession:
        """Get database session"""
        if self.db_session:
            return self.db_session
        return AsyncSessionLocal()
    
    async def update_match_stats(self, match_id: int) -> bool:
        """Update player statistics after match results are entered"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Get match with results
            match_stmt = (
                select(Match)
                .options(selectinload(Match.results))
                .where(Match.id == match_id)
            )
            match_result = await session.execute(match_stmt)
            match = match_result.scalar_one_or_none()
            
            if not match or not match.results:
                return False
            
            # Get all players from main list
            players_stmt = (
                select(Registration)
                .options(selectinload(Registration.user))
                .where(
                    and_(
                        Registration.match_id == match_id,
                        Registration.type == RegistrationType.MAIN_LIST
                    )
                )
            )
            players_result = await session.execute(players_stmt)
            registrations = players_result.scalars().all()
            
            if not registrations:
                return False
            
            # Process each player's stats
            for registration in registrations:
                if not registration.user:
                    continue
                
                user_id = registration.user.id
                
                # Get or create user stats
                stats_stmt = select(UserStats).where(UserStats.user_id == user_id)
                stats_result = await session.execute(stats_stmt)
                user_stats = stats_result.scalar_one_or_none()
                
                if not user_stats:
                    # Create new stats record if it doesn't exist
                    user_stats = UserStats(user_id=user_id)
                    session.add(user_stats)
                    await session.flush()
                
                # Update total matches count
                user_stats.total_matches += 1
                
                # Update win/loss/draw based on team
                match_results = match.results
                winning_team = match_results.winning_team
                
                # In a real application, we would have team assignments stored
                # For this implementation, we'll assume players are randomly assigned to teams
                # and update stats based on the winning team
                if winning_team == "draw":
                    user_stats.draws += 1
                else:
                    # Simplified logic: even player IDs are in red team, odd in green team
                    is_red_team = user_id % 2 == 0
                    
                    if (is_red_team and winning_team == "red") or (not is_red_team and winning_team == "green"):
                        user_stats.wins += 1
                    else:
                        user_stats.losses += 1
                
                # Update special achievements
                if match_results.best_player_id == user_id:
                    user_stats.mvp_count += 1
                
                if match_results.best_goal_player_id == user_id:
                    user_stats.best_goal_count += 1
                
                if match_results.best_save_player_id == user_id:
                    user_stats.best_save_count += 1
            
            # Commit all changes
            await session.commit()
            return True
            
        finally:
            if close_session:
                await session.close()
    
    async def get_user_stats(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Get player statistics"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Get user stats
            stats_stmt = (
                select(UserStats)
                .options(selectinload(UserStats.user))
                .where(UserStats.user_id == user_id)
            )
            stats_result = await session.execute(stats_stmt)
            user_stats = stats_result.scalar_one_or_none()
            
            if not user_stats:
                # Create empty stats object if not found
                return {
                    "user_id": user_id,
                    "total_matches": 0,
                    "wins": 0,
                    "draws": 0,
                    "losses": 0,
                    "win_rate": 0.0,
                    "mvp_count": 0,
                    "best_goal_count": 0,
                    "best_save_count": 0
                }
            
            # Calculate win rate
            total_results = user_stats.wins + user_stats.draws + user_stats.losses
            win_rate = (user_stats.wins / total_results * 100) if total_results > 0 else 0.0
            
            # Format stats as dictionary
            return {
                "user_id": user_id,
                "total_matches": user_stats.total_matches,
                "wins": user_stats.wins,
                "draws": user_stats.draws,
                "losses": user_stats.losses,
                "win_rate": round(win_rate, 1),
                "mvp_count": user_stats.mvp_count,
                "best_goal_count": user_stats.best_goal_count,
                "best_save_count": user_stats.best_save_count
            }
            
        finally:
            if close_session:
                await session.close()
    
    async def get_leaderboard(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get player leaderboard sorted by win rate"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Get all user stats with at least one match
            stats_stmt = (
                select(UserStats)
                .options(selectinload(UserStats.user))
                .where(UserStats.total_matches > 0)
            )
            stats_result = await session.execute(stats_stmt)
            all_stats = stats_result.scalars().all()
            
            # Calculate win rates and sort
            leaderboard = []
            for stats in all_stats:
                if not stats.user:
                    continue
                
                total_results = stats.wins + stats.draws + stats.losses
                win_rate = (stats.wins / total_results * 100) if total_results > 0 else 0.0
                
                leaderboard.append({
                    "user_id": stats.user_id,
                    "username": stats.user.username,
                    "full_name": stats.user.full_name,
                    "total_matches": stats.total_matches,
                    "wins": stats.wins,
                    "draws": stats.draws,
                    "losses": stats.losses,
                    "win_rate": round(win_rate, 1),
                    "best_player_count": stats.mvp_count,
                    "best_goal_count": stats.best_goal_count,
                    "best_save_count": stats.best_save_count
                })
            
            # Sort by win rate (descending)
            leaderboard.sort(key=lambda x: x["win_rate"], reverse=True)
            
            # Return top N players
            return leaderboard[:limit]
            
        finally:
            if close_session:
                await session.close()
    
    async def get_match_team_stats(self, match_id: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Get aggregated statistics for both teams in a match"""
        if self.db_session:
            session = self.db_session
            close_session = False
        else:
            session = self._get_session()
            close_session = True
        
        try:
            # Get match with results
            match_stmt = (
                select(Match)
                .options(selectinload(Match.results))
                .where(Match.id == match_id)
            )
            match_result = await session.execute(match_stmt)
            match = match_result.scalar_one_or_none()
            
            if not match:
                return ({}, {})
            
            # Get all players from main list
            players_stmt = (
                select(Registration)
                .options(selectinload(Registration.user))
                .options(selectinload(Registration.user, User.stats))
                .where(
                    and_(
                        Registration.match_id == match_id,
                        Registration.type == RegistrationType.MAIN_LIST
                    )
                )
            )
            players_result = await session.execute(players_stmt)
            registrations = players_result.scalars().all()
            
            # Initialize team stats
            red_team = {
                "player_count": 0,
                "total_matches": 0,
                "total_wins": 0,
                "total_mvps": 0,
                "avg_win_rate": 0.0,
                "players": []
            }
            
            green_team = {
                "player_count": 0,
                "total_matches": 0,
                "total_wins": 0,
                "total_mvps": 0,
                "avg_win_rate": 0.0,
                "players": []
            }
            
            # Process each player's stats
            for registration in registrations:
                if not registration.user:
                    continue
                
                user = registration.user
                user_stats = user.stats
                
                if not user_stats:
                    continue
                
                # Calculate win rate
                total_results = user_stats.wins + user_stats.draws + user_stats.losses
                win_rate = (user_stats.wins / total_results * 100) if total_results > 0 else 0.0
                
                player_data = {
                    "user_id": user.id,
                    "name": user.full_name,
                    "total_matches": user_stats.total_matches,
                    "wins": user_stats.wins,
                    "win_rate": round(win_rate, 1),
                    "mvp_count": user_stats.mvp_count
                }
                
                # Assign to team (simplified: even IDs to red, odd to green)
                if user.id % 2 == 0:
                    red_team["player_count"] += 1
                    red_team["total_matches"] += user_stats.total_matches
                    red_team["total_wins"] += user_stats.wins
                    red_team["total_mvps"] += user_stats.mvp_count
                    red_team["players"].append(player_data)
                else:
                    green_team["player_count"] += 1
                    green_team["total_matches"] += user_stats.total_matches
                    green_team["total_wins"] += user_stats.wins
                    green_team["total_mvps"] += user_stats.mvp_count
                    green_team["players"].append(player_data)
            
            # Calculate average win rates
            if red_team["player_count"] > 0:
                red_team["avg_win_rate"] = round(
                    red_team["total_wins"] / red_team["total_matches"] * 100 
                    if red_team["total_matches"] > 0 else 0.0, 
                    1
                )
            
            if green_team["player_count"] > 0:
                green_team["avg_win_rate"] = round(
                    green_team["total_wins"] / green_team["total_matches"] * 100
                    if green_team["total_matches"] > 0 else 0.0,
                    1
                )
            
            return (red_team, green_team)
            
        finally:
            if close_session:
                await session.close()