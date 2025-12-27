"""
Centralized configuration for Football Booking System
All application settings and environment variables are managed here
"""
import os
from typing import Optional, Union, List
from pydantic import Field, validator
from pydantic_settings import BaseSettings
from dotenv import load_dotenv

# Load environment variables
# Загружаем .env файл с приоритетом
load_dotenv(".env", override=True)


class DatabaseConfig(BaseSettings):
    """Database configuration settings"""
    
    url: str = Field(
        default="postgresql://user:password@localhost:5432/football_bot",
        description="Database connection URL"
    )
    
    def __init__(self, **kwargs):
        # Читаем DATABASE_URL из переменной окружения
        database_url = os.getenv('DATABASE_URL')
        if database_url:
            kwargs['url'] = database_url
        super().__init__(**kwargs)
    
    echo: bool = Field(
        default=False,
        env="DB_ECHO", 
        description="Enable SQL query logging"
    )
    pool_size: int = Field(
        default=10,
        env="DB_POOL_SIZE",
        description="Database connection pool size"
    )
    max_overflow: int = Field(
        default=20,
        env="DB_MAX_OVERFLOW",
        description="Maximum overflow connections"
    )
    pool_recycle: int = Field(
        default=3600,
        env="DB_POOL_RECYCLE",
        description="Connection recycle time in seconds"
    )
    
    @property
    def async_url(self) -> str:
        """Convert PostgreSQL URL to asyncpg format"""
        if self.url.startswith("postgresql://"):
            return self.url.replace("postgresql://", "postgresql+asyncpg://")
        return self.url
    
    class Config:
        env_prefix = ""


class TelegramConfig(BaseSettings):
    """Telegram bot configuration settings"""
    
    bot_token: str = Field(
        ...,
        env="TELEGRAM_BOT_TOKEN",
        description="Telegram bot token from BotFather"
    )
    admin_user_ids: Optional[str] = Field(
        default=None,
        env="TELEGRAM_ADMIN_USER_IDS",
        description="Admin Telegram IDs separated by comma"
    )
    admin_user_id: Optional[int] = Field(
        default=None,
        env="TELEGRAM_ADMIN_USER_ID",
        description="Primary admin Telegram ID (for backward compatibility)"
    )
    admin_username: Optional[str] = Field(
        default=None,
        env="TELEGRAM_ADMIN_USERNAME",
        description="Primary admin username for chat links (without @)"
    )

    webhook_url: Optional[str] = Field(
        default=None,
        env="TELEGRAM_WEBHOOK_URL",
        description="Webhook URL for Telegram bot"
    )
    mini_app_url: Optional[str] = Field(
        default=None,
        env="MINI_APP_URL",
        description="Mini App URL for Telegram Web App"
    )
    
    @validator('bot_token')
    def validate_bot_token(cls, v):
        if not v or len(v) < 10:
            raise ValueError("Invalid Telegram bot token")
        return v
    
    @property
    def all_admin_ids(self) -> List[int]:
        """Get all admin IDs"""
        admin_ids = []
        
        # Парсим админов из строки через запятую
        if self.admin_user_ids:
            try:
                ids_str = self.admin_user_ids.strip()
                if ids_str:
                    for id_str in ids_str.split(','):
                        id_str = id_str.strip()
                        if id_str:
                            admin_ids.append(int(id_str))
            except ValueError as e:
                raise ValueError(f"Invalid admin user IDs format: {e}")
        
        # Добавляем основного админа для обратной совместимости
        if self.admin_user_id and self.admin_user_id not in admin_ids:
            admin_ids.append(self.admin_user_id)
        
        # Если нет админов, возвращаем пустой список
        if not admin_ids:
            raise ValueError("No admin user IDs configured. Please set TELEGRAM_ADMIN_USER_IDS in .env file")
        
        return admin_ids
    
    class Config:
        env_prefix = "TELEGRAM_"


class PaymentConfig(BaseSettings):
    """Payment system configuration (YooKassa)"""
    
    secret_key: Optional[str] = Field(
        default=None,
        env="YOOKASSA_SECRET_KEY",
        description="YooKassa secret key for API requests"
    )
    
    shop_id: Optional[str] = Field(
        default=None,
        env="YOOKASSA_SHOP_ID",
        description="YooKassa shop ID (account ID)"
    )
    
    @validator('secret_key')
    def validate_secret_key(cls, v):
        # Allow None/empty values since this field is optional for development
        if v is not None and v.strip() == "":
            return None
        return v
    
    @validator('shop_id')
    def validate_shop_id(cls, v):
        # Allow None/empty values since this field is optional for development
        if v is not None and v.strip() == "":
            return None
        return v
    
    class Config:
        env_prefix = "YOOKASSA_"


class ServerConfig(BaseSettings):
    """Server configuration settings"""
    
    host: str = Field(
        default="0.0.0.0",
        env="HOST",
        description="Server host"
    )
    port: int = Field(
        default=8000,
        env="PORT",
        description="Server port"
    )
    reload: bool = Field(
        default=False,
        env="RELOAD",
        description="Enable auto-reload in development"
    )
    run_bot: bool = Field(
        default=True,
        env="RUN_BOT",
        description="Whether to run Telegram bot alongside API"
    )
    workers: int = Field(
        default=1,
        env="WORKERS",
        description="Number of worker processes"
    )
    
    @validator('port')
    def validate_port(cls, v):
        if not 1 <= v <= 65535:
            raise ValueError("Port must be between 1 and 65535")
        return v


class SecurityConfig(BaseSettings):
    """Security configuration settings"""
    
    admin_token: Optional[str] = Field(
        default=None,
        env="ADMIN_TOKEN",
        description="Admin authentication token"
    )
    cors_origins: Union[str, List[str]] = Field(
        default=["*"],
        env="CORS_ORIGINS",
        description="CORS allowed origins"
    )
    rate_limit_per_minute: int = Field(
        default=60,
        env="RATE_LIMIT_PER_MINUTE",
        description="API rate limit per minute"
    )
    
    @validator('cors_origins', pre=True)
    def parse_cors_origins(cls, v):
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",")]
        return v


class LoggingConfig(BaseSettings):
    """Logging configuration settings"""
    
    level: str = Field(
        default="INFO",
        env="LOG_LEVEL",
        description="Logging level"
    )
    format: str = Field(
        default="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        env="LOG_FORMAT",
        description="Log message format"
    )
    file_max_bytes: int = Field(
        default=10485760,  # 10MB
        env="LOG_FILE_MAX_BYTES",
        description="Maximum log file size in bytes"
    )
    file_backup_count: int = Field(
        default=5,
        env="LOG_FILE_BACKUP_COUNT",
        description="Number of backup log files to keep"
    )
    
    @validator('level')
    def validate_log_level(cls, v):
        valid_levels = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
        if v.upper() not in valid_levels:
            raise ValueError(f"Log level must be one of: {', '.join(valid_levels)}")
        return v.upper()


class AppConfig(BaseSettings):
    """Main application configuration"""
    
    name: str = Field(
        default="Football Booking System",
        env="APP_NAME",
        description="Application name"
    )
    version: str = Field(
        default="2.0.0",
        env="APP_VERSION",
        description="Application version"
    )
    environment: str = Field(
        default="development",
        env="ENVIRONMENT",
        description="Application environment"
    )
    debug: bool = Field(
        default=False,
        env="DEBUG",
        description="Enable debug mode"
    )
    timezone: str = Field(
        default="Europe/Moscow",
        env="TIMEZONE",
        description="Application timezone"
    )
    
    # Sub-configurations
    database: DatabaseConfig = DatabaseConfig()
    telegram: TelegramConfig = TelegramConfig()
    payment: PaymentConfig = PaymentConfig()
    server: ServerConfig = ServerConfig()
    security: SecurityConfig = SecurityConfig()
    logging: LoggingConfig = LoggingConfig()
    
    @validator('environment')
    def validate_environment(cls, v):
        valid_envs = ['development', 'testing', 'staging', 'production']
        if v not in valid_envs:
            raise ValueError(f"Environment must be one of: {', '.join(valid_envs)}")
        return v
    
    @property
    def is_development(self) -> bool:
        return self.environment == "development"
    
    @property
    def is_production(self) -> bool:
        return self.environment == "production"
    
    @property
    def is_testing(self) -> bool:
        return self.environment == "testing"
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"  # Ignore extra fields from environment


# Global configuration instance
config = AppConfig()


def get_config() -> AppConfig:
    """Get the global configuration instance"""
    return config


def reload_config() -> AppConfig:
    """Reload configuration from environment"""
    global config
    config = AppConfig()
    return config


# Convenience functions for backward compatibility
def get_database_url() -> str:
    """Get database URL"""
    return config.database.url


def get_async_database_url() -> str:
    """Get async database URL"""
    return config.database.async_url


def get_telegram_token() -> str:
    """Get Telegram bot token"""
    return config.telegram.bot_token


def get_admin_user_id() -> Optional[int]:
    """Get primary admin user ID (for backward compatibility)"""
    return config.telegram.admin_user_id

def get_all_admin_ids() -> List[int]:
    """Get all admin user IDs"""
    return config.telegram.all_admin_ids

def is_admin_user(telegram_id: int) -> bool:
    """Check if telegram_id is an admin"""
    return telegram_id in config.telegram.all_admin_ids


def get_yookassa_secret_key() -> Optional[str]:
    """Get YooKassa secret key"""
    return config.payment.secret_key


def get_yookassa_shop_id() -> Optional[str]:
    """Get YooKassa shop ID"""
    return config.payment.shop_id


def is_development() -> bool:
    """Check if running in development mode"""
    return config.is_development


def is_production() -> bool:
    """Check if running in production mode"""
    return config.is_production


# Export commonly used configurations
__all__ = [
    'config',
    'get_config',
    'reload_config',
    'AppConfig',
    'DatabaseConfig',
    'TelegramConfig', 
    'PaymentConfig',
    'ServerConfig',
    'SecurityConfig',
    'LoggingConfig',
    # Convenience functions
    'get_database_url',
    'get_async_database_url',
    'get_telegram_token',
    'get_admin_user_id',
    'get_all_admin_ids',
    'is_admin_user',
    'get_yookassa_secret_key',
    'get_yookassa_shop_id',
    'is_development',
    'is_production'
]