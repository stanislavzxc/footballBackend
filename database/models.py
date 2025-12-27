"""
Database models for Football Booking System
All models are centralized here for better organization
"""
import enum
from datetime import datetime
from typing import Optional
from sqlalchemy import (
    Column, Integer, BigInteger, String, Boolean, DateTime, ForeignKey, 
    Enum, Text, Numeric, Index, UniqueConstraint
)
from sqlalchemy.orm import relationship, validates
from sqlalchemy.sql import func

from .config import Base


# Enums
class MatchStatus(enum.Enum):
    """Match status enumeration"""
    open = "open"
    closed = "closed" 
    completed = "completed"
    cancelled = "cancelled"


class RegistrationType(enum.Enum):
    """Registration type enumeration"""
    main_list = "main_list"
    reserve = "reserve"
    
    # Для обратной совместимости с кодом, использующим верхний регистр
    MAIN_LIST = "main_list"
    RESERVE = "reserve"


class PaymentStatus(enum.Enum):
    """Payment status enumeration"""
    pending = "pending"
    paid = "paid"
    failed = "failed"
    refunded = "refunded"
    
    # Для обратной совместимости с кодом, использующим верхний регистр
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"
    REFUNDED = "refunded"


class RefundStatus(enum.Enum):
    """Refund status enumeration"""
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    PROCESSED = "PROCESSED"
    REJECTED = "REJECTED"


class QuestionStatus(enum.Enum):
    """Question status enumeration"""
    PENDING = "pending"
    ANSWERED = "answered"
    CLOSED = "closed"


class NotificationStatus(enum.Enum):
    """Notification status enumeration"""
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class LogLevel(enum.Enum):
    """Log level enumeration"""
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class LogType(enum.Enum):
    """Log type enumeration"""
    BOT_ACTIVATION = "bot_activation"
    CHANNEL_JOIN = "channel_join"
    NEW_POST = "new_post"
    REGISTRATION = "registration"
    CANCELLATION = "cancellation"
    COMMENT = "comment"
    NOTIFICATION = "notification"
    PAYMENT = "payment"
    PAYMENT_CHECK = "payment_check"
    PAYMENT_TIMEOUT = "payment_timeout"
    PAYMENT_REFUND = "payment_refund"
    RATE_LIMIT = "rate_limit"
    API_ERROR = "api_error"
    ADMIN_ACTION = "admin_action"
    SYSTEM = "system"


# Models
class User(Base):
    """User model for Telegram users"""
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    telegram_id = Column(BigInteger, unique=True, index=True, nullable=False)
    username = Column(String(255), nullable=True, index=True)
    full_name = Column(String(255), nullable=True)
    in_channel = Column(Boolean, nullable=True)
    is_admin = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now(), nullable=False)
    

    
    # Relationships
    registrations = relationship("Registration", back_populates="user", cascade="all, delete-orphan")
    stats = relationship("UserStats", back_populates="user", uselist=False, cascade="all, delete-orphan")
    refund_requests = relationship("RefundRequest", back_populates="user", cascade="all, delete-orphan")
    questions = relationship("Question", back_populates="user", cascade="all, delete-orphan")
    chat_messages = relationship("ChatMessage", foreign_keys="ChatMessage.user_id", back_populates="user", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")
    
    # Match results relationships
    mvp_results = relationship("MatchResult", foreign_keys="MatchResult.best_player_id", back_populates="best_player")
    best_goal_results = relationship("MatchResult", foreign_keys="MatchResult.best_goal_player_id", back_populates="best_goal_player")
    best_save_results = relationship("MatchResult", foreign_keys="MatchResult.best_save_player_id", back_populates="best_save_player")
    
    @validates('telegram_id')
    def validate_telegram_id(self, key, telegram_id):
        if telegram_id <= 0:
            raise ValueError("Telegram ID must be positive")
        return telegram_id
    
    @validates('full_name')
    def validate_full_name(self, key, full_name):
        if full_name and not full_name.strip():
            return None
        return full_name.strip() if full_name else None
    

    
    @property
    def first_name(self) -> str:
        """Получаем имя из full_name"""
        if self.full_name:
            return self.full_name.split()[0] if self.full_name.split() else ""
        return ""
    
    @property
    def last_name(self) -> str:
        """Получаем фамилию из full_name"""
        if self.full_name:
            parts = self.full_name.split()
            return " ".join(parts[1:]) if len(parts) > 1 else ""
        return ""
    
    def __repr__(self):
        return f"<User(id={self.id}, telegram_id={self.telegram_id}, username={self.username})>"


class Venue(Base):
    """Venue model for match locations"""
    __tablename__ = "venues"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    address = Column(Text, nullable=False)
    surface_type = Column(String(50), nullable=False)  # grass, artificial_grass, indoor
    capacity = Column(Integer, nullable=True)
    has_showers = Column(Boolean, default=False, nullable=False)
    has_drinking_water = Column(Boolean, default=False, nullable=False)
    has_parking = Column(Boolean, default=False, nullable=False)
    contact_phone = Column(String(20), nullable=True)
    notes = Column(Text, nullable=True)
    image_url = Column(String(500), nullable=True)  # URL изображения площадки
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    
    # Relationships
    matches = relationship("Match", back_populates="venue")
    
    @validates('name')
    def validate_name(self, key, name):
        if not name or not name.strip():
            raise ValueError("Venue name cannot be empty")
        return name.strip()
    
    @validates('surface_type')
    def validate_surface_type(self, key, surface_type):
        valid_types = ['grass', 'artificial_grass', 'indoor', 'parquet', 'rubber']
        if surface_type not in valid_types:
            raise ValueError(f"Surface type must be one of: {', '.join(valid_types)}")
        return surface_type
    
    def __repr__(self):
        return f"<Venue(id={self.id}, name={self.name})>"


class Match(Base):
    """Match model for football matches"""
    __tablename__ = "matches"
    
    id = Column(Integer, primary_key=True, index=True)
    date = Column(DateTime, nullable=False, index=True)
    start_time = Column(DateTime, nullable=False, index=True)
    end_time = Column(DateTime, nullable=False)
    venue_id = Column(Integer, ForeignKey("venues.id"), nullable=False)
    max_players = Column(Integer, nullable=False)
    price = Column(Numeric(10, 2), nullable=False, default=0)
    status = Column(Enum(MatchStatus, name='match_status'), default=MatchStatus.open, nullable=False, index=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    venue = relationship("Venue", back_populates="matches")
    registrations = relationship("Registration", back_populates="match", cascade="all, delete-orphan")
    results = relationship("MatchResult", back_populates="match", uselist=False, cascade="all, delete-orphan")
    
    # Indexes
    __table_args__ = (
        Index('idx_match_datetime_status', 'start_time', 'status'),
        Index('idx_match_venue_date', 'venue_id', 'date'),
    )
    
    @validates('start_time', 'end_time')
    def validate_times(self, key, time_value):
        if key == 'end_time' and hasattr(self, 'start_time') and self.start_time:
            if time_value <= self.start_time:
                raise ValueError("End time must be after start time")
        return time_value
    
    @validates('max_players')
    def validate_max_players(self, key, max_players):
        if max_players < 1 or max_players > 30:
            raise ValueError("Max players must be between 1 and 30")
        return max_players
    
    @validates('price')
    def validate_price(self, key, price):
        if price < 0:
            raise ValueError("Price cannot be negative")
        return price
    
    @property
    def duration_hours(self):
        """Calculate match duration in hours"""
        if self.start_time and self.end_time:
            duration = self.end_time - self.start_time
            return duration.total_seconds() / 3600
        return 0
    
    @property
    def is_full(self):
        """Check if match is full (main list)"""
        main_list_count = sum(1 for reg in self.registrations if reg.type == RegistrationType.MAIN_LIST)
        return main_list_count >= self.max_players
    
    def __repr__(self):
        return f"<Match(id={self.id}, date={self.date}, venue={self.venue_id})>"


class Registration(Base):
    """Registration model for user match registrations"""
    __tablename__ = "registrations"
    
    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(Integer, ForeignKey("matches.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    type = Column(Enum(RegistrationType, name='registration_type'), nullable=False, index=True)
    payment_status = Column(Enum(PaymentStatus, name='payment_status'), nullable=True, index=True)
    payment_id = Column(String(255), nullable=True, unique=True)
    payment_amount = Column(Numeric(10, 2), nullable=True)
    registered_at = Column(DateTime, default=func.now(), nullable=False)
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    match = relationship("Match", back_populates="registrations")
    user = relationship("User", back_populates="registrations")
    
    # Constraints
    __table_args__ = (
        UniqueConstraint('match_id', 'user_id', name='uq_registration_match_user'),
        Index('idx_registration_match_type', 'match_id', 'type'),
        Index('idx_registration_user_date', 'user_id', 'registered_at'),
    )
    
    @validates('payment_amount')
    def validate_payment_amount(self, key, amount):
        if amount is not None and amount < 0:
            raise ValueError("Payment amount cannot be negative")
        return amount
    
    def __repr__(self):
        return f"<Registration(id={self.id}, match_id={self.match_id}, user_id={self.user_id}, type={self.type})>"


class MatchResult(Base):
    """Match result model for storing match outcomes"""
    __tablename__ = "match_results"
    
    id = Column(Integer, primary_key=True, index=True)
    match_id = Column(Integer, ForeignKey("matches.id"), nullable=False, unique=True)
    winning_team = Column(String(20), nullable=False)  # red, green, blue, draw
    red_team_score = Column(Integer, default=0, nullable=False)
    green_team_score = Column(Integer, default=0, nullable=False)
    blue_team_score = Column(Integer, default=0, nullable=False)
    best_player_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    best_goal_player_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    best_save_player_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    
    # Relationships
    match = relationship("Match", back_populates="results")
    best_player = relationship("User", foreign_keys=[best_player_id], back_populates="mvp_results")
    best_goal_player = relationship("User", foreign_keys=[best_goal_player_id], back_populates="best_goal_results")
    best_save_player = relationship("User", foreign_keys=[best_save_player_id], back_populates="best_save_results")
    
    @validates('winning_team')
    def validate_winning_team(self, key, team):
        valid_teams = ['red', 'green', 'blue', 'draw']
        if team not in valid_teams:
            raise ValueError(f"Winning team must be one of: {', '.join(valid_teams)}")
        return team
    
    @validates('red_team_score', 'green_team_score', 'blue_team_score')
    def validate_scores(self, key, score):
        if score < 0:
            raise ValueError("Score cannot be negative")
        return score
    
    def __repr__(self):
        return f"<MatchResult(id={self.id}, match_id={self.match_id}, winner={self.winning_team})>"


class UserStats(Base):
    """User statistics model"""
    __tablename__ = "user_stats"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True)
    total_matches = Column(Integer, default=0, nullable=False)
    wins = Column(Integer, default=0, nullable=False)
    draws = Column(Integer, default=0, nullable=False)
    losses = Column(Integer, default=0, nullable=False)
    mvp_count = Column(Integer, default=0, nullable=False)
    best_goal_count = Column(Integer, default=0, nullable=False)
    best_save_count = Column(Integer, default=0, nullable=False)
    total_goals = Column(Integer, default=0, nullable=False)
    total_saves = Column(Integer, default=0, nullable=False)
    last_match_date = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User", back_populates="stats")
    
    @property
    def win_rate(self):
        """Calculate win rate percentage"""
        if self.total_matches == 0:
            return 0.0
        return (self.wins / self.total_matches) * 100
    
    @property
    def games_played(self):
        """Total games played"""
        return self.wins + self.draws + self.losses
    
    def __repr__(self):
        return f"<UserStats(user_id={self.user_id}, matches={self.total_matches}, wins={self.wins})>"


class RefundRequest(Base):
    """Refund request model"""
    __tablename__ = "refund_requests"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    match_id = Column(Integer, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    registration_id = Column(Integer, ForeignKey("registrations.id"), nullable=True)
    amount = Column(Numeric(10, 2), nullable=False)
    reason = Column(Text, nullable=True)
    status = Column(Enum(RefundStatus, name='refund_status'), default=RefundStatus.PENDING, nullable=False, index=True)
    refund_id = Column(String(255), nullable=True, index=True)  # YooKassa refund ID
    admin_notes = Column(Text, nullable=True)
    processed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User", back_populates="refund_requests")
    match = relationship("Match", foreign_keys=[match_id])
    
    @validates('amount')
    def validate_amount(self, key, amount):
        if amount <= 0:
            raise ValueError("Refund amount must be positive")
        return amount
    
    def __repr__(self):
        return f"<RefundRequest(id={self.id}, user_id={self.user_id}, amount={self.amount}, status={self.status})>"


class Question(Base):
    """User question model"""
    __tablename__ = "questions"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    question_text = Column(Text, nullable=False)
    answer_text = Column(Text, nullable=True)
    status = Column(Enum(QuestionStatus, name='question_status'), default=QuestionStatus.PENDING, nullable=False, index=True)
    answered_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User", back_populates="questions")
    
    @validates('question_text')
    def validate_question_text(self, key, text):
        if not text or not text.strip():
            raise ValueError("Question text cannot be empty")
        if len(text.strip()) > 1000:
            raise ValueError("Question text too long (max 1000 characters)")
        return text.strip()
    
    def __repr__(self):
        return f"<Question(id={self.id}, user_id={self.user_id}, status={self.status})>"


class ChatMessage(Base):
    """Chat message model for user-admin conversations"""
    __tablename__ = "chat_messages"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    admin_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # NULL if message from user
    message_text = Column(Text, nullable=False)
    is_from_admin = Column(Boolean, default=False, nullable=False, index=True)
    created_at = Column(DateTime, default=func.now(), nullable=False, index=True)
    read_by_user = Column(Boolean, default=False, nullable=False)
    read_by_admin = Column(Boolean, default=False, nullable=False)
    
    # Relationships
    user = relationship("User", foreign_keys=[user_id], back_populates="chat_messages")
    admin = relationship("User", foreign_keys=[admin_id])
    
    @validates('message_text')
    def validate_message_text(self, key, text):
        if not text or not text.strip():
            raise ValueError("Message text cannot be empty")
        if len(text.strip()) > 2000:
            raise ValueError("Message text too long (max 2000 characters)")
        return text.strip()
    
    def __repr__(self):
        return f"<ChatMessage(id={self.id}, user_id={self.user_id}, is_from_admin={self.is_from_admin})>"


class Notification(Base):
    """Notification model for tracking sent messages"""
    __tablename__ = "notifications"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    message = Column(Text, nullable=False)
    status = Column(Enum(NotificationStatus, name='notification_status'), default=NotificationStatus.PENDING, nullable=False, index=True)
    notification_type = Column(String(50), nullable=False, index=True)  # payment, match, admin, etc.
    related_match_id = Column(Integer, ForeignKey("matches.id", ondelete="SET NULL"), nullable=True)
    sent_at = Column(DateTime, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User", back_populates="notifications")
    
    @validates('message')
    def validate_message(self, key, message):
        if not message or not message.strip():
            raise ValueError("Notification message cannot be empty")
        return message.strip()
    
    @validates('notification_type')
    def validate_notification_type(self, key, notif_type):
        valid_types = ['payment', 'match', 'admin', 'registration', 'refund', 'system']
        if notif_type not in valid_types:
            raise ValueError(f"Notification type must be one of: {', '.join(valid_types)}")
        return notif_type
    
    def __repr__(self):
        return f"<Notification(id={self.id}, user_id={self.user_id}, type={self.notification_type}, status={self.status})>"


class SystemLog(Base):
    """System log model for tracking system events"""
    __tablename__ = "system_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=func.now(), nullable=False, index=True)
    level = Column(String(20), default="info", nullable=False, index=True)
    log_type = Column(String(50), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    match_id = Column(Integer, ForeignKey("matches.id", ondelete="SET NULL"), nullable=True)
    message = Column(Text, nullable=False)
    details = Column(Text, nullable=True)
    ip_address = Column(String(45), nullable=True)  # IPv6 support
    user_agent = Column(Text, nullable=True)
    
    # Relationships
    user = relationship("User")
    match = relationship("Match")
    
    @validates('message')
    def validate_message(self, key, message):
        if not message or not message.strip():
            raise ValueError("Log message cannot be empty")
        return message.strip()
    
    def __repr__(self):
        return f"<SystemLog(id={self.id}, level={self.level}, type={self.log_type}, timestamp={self.timestamp})>"