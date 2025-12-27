"""Pydantic schemas for API request/response models"""
from datetime import datetime, date
from decimal import Decimal
from typing import Optional, List, Dict, Any, Union
from pydantic import BaseModel, Field, validator, ConfigDict
from database import MatchStatus, RegistrationType, PaymentStatus, RefundStatus, QuestionStatus
from api.security import validate_and_sanitize_input


class VenueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    name: str
    address: str
    surface_type: str
    capacity: Optional[int] = None
    has_showers: bool
    has_drinking_water: bool
    has_parking: bool
    contact_phone: Optional[str] = None
    notes: Optional[str] = None
    image_url: Optional[str] = None
    is_active: bool


class VenueCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    address: str = Field(..., min_length=1)
    surface_type: str = Field(..., pattern="^(grass|artificial_grass|indoor|parquet|rubber)$")
    capacity: Optional[int] = Field(None, gt=0, le=50)
    has_showers: bool = False
    has_drinking_water: bool = False
    has_parking: bool = False
    contact_phone: Optional[str] = Field(None, max_length=20)
    notes: Optional[str] = None
    image_url: Optional[str] = Field(None, max_length=500)
    
    @validator('name', pre=True)
    def sanitize_name(cls, v):
        if v is None:
            return None
        return validate_and_sanitize_input(v, "name", max_length=255)
    
    @validator('address', pre=True)
    def sanitize_address(cls, v):
        if v is None:
            return None
        return validate_and_sanitize_input(v, "address", max_length=500)
    
    @validator('notes', pre=True)
    def sanitize_notes(cls, v):
        if v is None:
            return None
        return validate_and_sanitize_input(v, "notes", max_length=1000)


class VenueUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    address: Optional[str] = Field(None, min_length=1)
    surface_type: Optional[str] = Field(None, pattern="^(grass|artificial_grass|indoor|parquet|rubber)$")
    capacity: Optional[int] = Field(None, gt=0, le=50)
    has_showers: Optional[bool] = None
    has_drinking_water: Optional[bool] = None
    has_parking: Optional[bool] = None
    contact_phone: Optional[str] = Field(None, max_length=20)
    notes: Optional[str] = None
    image_url: Optional[str] = Field(None, max_length=500)
    is_active: Optional[bool] = None


class MatchCreateRequest(BaseModel):
    date: date
    start_time: datetime
    end_time: datetime
    venue_id: int = Field(..., gt=0)
    price: Decimal = Field(..., ge=0, decimal_places=2)
    description: Optional[str] = None
    
    @validator('description', pre=True)
    def sanitize_description(cls, v):
        if v is None:
            return None
        return validate_and_sanitize_input(v, "description", max_length=2000)
    
    @validator('end_time')
    def end_time_must_be_after_start_time(cls, v, values):
        if 'start_time' in values and v <= values['start_time']:
            raise ValueError('End time must be after start time')
        return v
    
    @validator('start_time')
    def start_time_must_be_in_future(cls, v):
        if v <= datetime.utcnow():
            raise ValueError('Start time must be in the future')
        return v


class MatchResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    match_id: int
    winning_team: str
    red_team_score: int
    green_team_score: int
    blue_team_score: int
    best_player_id: Optional[int] = None
    best_goal_player_id: Optional[int] = None
    best_save_player_id: Optional[int] = None
    best_player: Optional['UserResponse'] = None
    best_goal_player: Optional['UserResponse'] = None
    best_save_player: Optional['UserResponse'] = None
    notes: Optional[str] = None
    created_at: datetime
    
    @classmethod
    def from_orm_safe(cls, match_result):
        """Safe from_orm method that doesn't try to access unloaded relationships"""
        data = {
            'id': match_result.id,
            'match_id': match_result.match_id,
            'winning_team': match_result.winning_team,
            'red_team_score': match_result.red_team_score,
            'green_team_score': match_result.green_team_score,
            'blue_team_score': match_result.blue_team_score,
            'best_player_id': match_result.best_player_id,
            'best_goal_player_id': match_result.best_goal_player_id,
            'best_save_player_id': match_result.best_save_player_id,
            'notes': match_result.notes,
            'created_at': match_result.created_at,
            'best_player': None,
            'best_goal_player': None,
            'best_save_player': None
        }
        
        # Безопасно пытаемся получить связанные объекты
        try:
            if hasattr(match_result, 'best_player') and match_result.best_player:
                data['best_player'] = UserResponse.model_validate(match_result.best_player)
        except:
            pass
            
        try:
            if hasattr(match_result, 'best_goal_player') and match_result.best_goal_player:
                data['best_goal_player'] = UserResponse.model_validate(match_result.best_goal_player)
        except:
            pass
            
        try:
            if hasattr(match_result, 'best_save_player') and match_result.best_save_player:
                data['best_save_player'] = UserResponse.model_validate(match_result.best_save_player)
        except:
            pass
        
        return cls.model_validate(data)


class MatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    date: datetime
    start_time: datetime
    end_time: datetime
    venue_id: int
    max_players: int
    price: Decimal
    status: MatchStatus
    description: Optional[str] = None
    venue: Optional[VenueResponse] = None
    results: Optional[MatchResultResponse] = None
    created_at: datetime
    updated_at: datetime
    
    @classmethod
    def from_orm(cls, match):
        """Custom from_orm method to handle timezone conversion"""
        from utils.time_utils import utc_naive_to_moscow
        
        # Конвертируем UTC время из БД в московское для фронтенда
        moscow_start_time = utc_naive_to_moscow(match.start_time)
        moscow_end_time = utc_naive_to_moscow(match.end_time)
        moscow_created_at = utc_naive_to_moscow(match.created_at)
        moscow_updated_at = utc_naive_to_moscow(match.updated_at)
        
        # Создаем объект с московским временем
        data = {
            'id': match.id,
            'date': match.date,
            'start_time': moscow_start_time.replace(tzinfo=None),  # Убираем timezone info для JSON
            'end_time': moscow_end_time.replace(tzinfo=None),
            'venue_id': match.venue_id,
            'max_players': match.max_players,
            'price': match.price,
            'status': match.status,
            'description': match.description,
            'venue': VenueResponse.model_validate(match.venue) if match.venue else None,
            'results': MatchResultResponse.from_orm_safe(match.results) if match.results else None,
            'created_at': moscow_created_at.replace(tzinfo=None),
            'updated_at': moscow_updated_at.replace(tzinfo=None)
        }
        
        return cls.model_validate(data)
    
    @property
    def duration_hours(self) -> float:
        """Calculate match duration in hours"""
        duration = self.end_time - self.start_time
        return duration.total_seconds() / 3600


class MatchResultRequest(BaseModel):
    winning_team: str = Field(..., pattern="^(red|green|blue|draw)$")
    red_team_score: Optional[int] = Field(default=0, ge=0)
    green_team_score: Optional[int] = Field(default=0, ge=0)
    blue_team_score: Optional[int] = Field(default=0, ge=0)
    best_player_id: Optional[int] = None
    best_goal_player_id: Optional[int] = None
    best_save_player_id: Optional[int] = None
    notes: Optional[str] = None
    
    @validator('notes', pre=True)
    def sanitize_notes(cls, v):
        if v is None:
            return None
        return validate_and_sanitize_input(v, "notes", max_length=2000)


class MatchListResponse(BaseModel):
    matches: List[MatchResponse]
    total: int


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    telegram_id: int
    username: Optional[str] = None
    full_name: Optional[str] = None
    in_channel: Optional[bool] = None
    is_admin: bool
    is_active: bool
    
    # Computed properties - будут вычислены автоматически из модели
    first_name: Optional[str] = None
    last_name: Optional[str] = None


class UserStatsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    user_id: int
    total_matches: int
    wins: int
    draws: int
    losses: int
    mvp_count: int
    best_goal_count: int
    best_save_count: int
    total_goals: int
    total_saves: int
    last_match_date: Optional[datetime] = None
    
    @property
    def win_rate(self) -> float:
        """Calculate win rate percentage"""
        if self.total_matches == 0:
            return 0.0
        return (self.wins / self.total_matches) * 100
    
    @property
    def games_played(self) -> int:
        """Total games played"""
        return self.wins + self.draws + self.losses


class RegistrationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    match_id: int
    user_id: int
    type: RegistrationType
    payment_status: Optional[PaymentStatus] = None
    payment_id: Optional[str] = None
    payment_amount: Optional[Decimal] = None
    registered_at: datetime
    updated_at: datetime
    user: Optional[UserResponse] = None


class RegistrationCreateRequest(BaseModel):
    match_id: int = Field(..., gt=0)
    user_id: int = Field(..., gt=0)
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None


class RegistrationListResponse(BaseModel):
    main_list: List[RegistrationResponse]
    reserve: List[RegistrationResponse]
    total_main_list: int
    total_reserve: int


class NotificationRequest(BaseModel):
    user_ids: List[int] = Field(..., min_items=1)
    message: str = Field(..., min_length=1, max_length=4096)
    notification_type: str = Field(default="admin", pattern="^(payment|match|admin|registration|refund|system)$")
    
    @validator('message', pre=True)
    def sanitize_message(cls, v):
        if not v:
            return v
        return validate_and_sanitize_input(v, "message", max_length=4096)


class NotificationResponse(BaseModel):
    success: bool
    sent_count: int
    total_count: int


class RefundResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    user_id: int
    match_id: int
    registration_id: Optional[int] = None
    amount: Decimal
    reason: Optional[str] = None
    status: RefundStatus
    admin_notes: Optional[str] = None
    processed_at: Optional[datetime] = None
    created_at: datetime
    user: Optional[UserResponse] = None


class RefundCreateRequest(BaseModel):
    user_id: int = Field(..., gt=0)
    match_id: int = Field(..., gt=0)
    registration_id: Optional[int] = None
    amount: Decimal = Field(..., gt=0, decimal_places=2)
    reason: Optional[str] = None


class RefundListResponse(BaseModel):
    refunds: List[RefundResponse]
    total: int


class RefundUpdateRequest(BaseModel):
    status: RefundStatus
    admin_notes: Optional[str] = None


class QuestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    user_id: int
    question_text: str
    answer_text: Optional[str] = None
    status: QuestionStatus
    answered_at: Optional[datetime] = None
    created_at: datetime
    user: Optional[UserResponse] = None


class QuestionCreateRequest(BaseModel):
    user_id: int = Field(..., gt=0)
    question_text: str = Field(..., min_length=1, max_length=1000)
    
    @validator('question_text', pre=True)
    def sanitize_question_text(cls, v):
        if not v:
            return v
        return validate_and_sanitize_input(v, "question_text", max_length=1000)


class QuestionListResponse(BaseModel):
    questions: List[QuestionResponse]
    total: int


class QuestionAnswerRequest(BaseModel):
    answer: str = Field(..., min_length=1, max_length=2000)
    
    @validator('answer', pre=True)
    def sanitize_answer(cls, v):
        if not v:
            return v
        return validate_and_sanitize_input(v, "answer", max_length=2000)


class PaymentCreateRequest(BaseModel):
    registration_id: int = Field(..., gt=0)
    amount: Decimal = Field(..., gt=0, decimal_places=2)
    description: Optional[str] = Field(None, max_length=255)
    return_url: str = Field(..., min_length=5)
    
    @validator('return_url')
    def validate_return_url(cls, v):
        if not v.startswith(('http://', 'https://')):
            raise ValueError('Return URL must be a valid HTTP or HTTPS URL')
        return v


class PaymentCreateResponse(BaseModel):
    success: bool
    payment_id: Optional[str] = None
    confirmation_url: Optional[str] = None
    status: Optional[str] = None





class PaymentCheckResponse(BaseModel):
    success: bool
    status: str
    message: str


class ErrorResponse(BaseModel):
    detail: str
    error_code: Optional[str] = None
    timestamp: Optional[datetime] = None


# Health check and system info schemas
class HealthCheckResponse(BaseModel):
    status: str
    timestamp: datetime
    version: str = "1.0.0"
    database: bool
    services: Dict[str, bool]


class SystemInfoResponse(BaseModel):
    version: str
    environment: str
    database_status: bool
    total_users: int
    total_matches: int
    active_matches: int


class UserCreateRequest(BaseModel):
    telegram_id: int = Field(..., gt=0)
    username: Optional[str] = Field(None, max_length=255)
    full_name: Optional[str] = Field(None, max_length=255)
    in_channel: Optional[bool] = Field(None)


class MatchPlayersResponse(BaseModel):
    players: List[Dict[str, Any]]
    total_count: int
    max_players: int


class UserHistoryResponse(BaseModel):
    history: List[Dict[str, Any]]


class LeaderboardResponse(BaseModel):
    leaderboard: List[Dict[str, Any]]


class VenuesResponse(BaseModel):
    venues: List[Dict[str, Any]]


class FAQResponse(BaseModel):
    sections: List[Dict[str, Any]]
    contact_info: Dict[str, str]


class QuestionCreateRequest(BaseModel):
    user_id: int = Field(..., gt=0)
    question_text: str = Field(..., min_length=1, max_length=1000)
    
    @validator('question_text', pre=True)
    def sanitize_question_text(cls, v):
        if not v:
            return v
        return validate_and_sanitize_input(v, "question_text", max_length=1000)


class SystemStatsResponse(BaseModel):
    total_users: int
    total_matches: int
    active_matches: int
    completed_matches: int
    total_registrations: int
    pending_refunds: int
    pending_questions: int


# Rebuild models to resolve forward references
MatchResultResponse.model_rebuild()
RegistrationResponse.model_rebuild()
RefundResponse.model_rebuild()
QuestionResponse.model_rebuild()