"""
Logging configuration for the football booking system.
"""
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from config import config

# Create logs directory if it doesn't exist
logs_dir = Path("logs")
logs_dir.mkdir(exist_ok=True)

# Configure logging
def setup_logger(name: str, log_file: str, level: str = None):
    """Function to setup a logger with file and console handlers."""
    # Use centralized config for logging level
    log_level = getattr(logging, level or config.logging.level)
    
    # Create formatter using centralized config
    formatter = logging.Formatter(
        config.logging.format,
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # Create handlers with centralized config
    file_handler = RotatingFileHandler(
        logs_dir / log_file,
        maxBytes=config.logging.file_max_bytes,
        backupCount=config.logging.file_backup_count
    )
    file_handler.setFormatter(formatter)
    
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    
    # Create logger
    logger = logging.getLogger(name)
    logger.setLevel(log_level)
    
    # Clear existing handlers to avoid duplicates
    logger.handlers.clear()
    
    # Add handlers to logger
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    return logger

# Create loggers for different components using centralized config
api_logger = setup_logger('api', 'api.log')
bot_logger = setup_logger('bot', 'bot.log')
payment_logger = setup_logger('payment', 'payment.log')
service_logger = setup_logger('service', 'service.log')
db_logger = setup_logger('db', 'db.log')

# Function to log exceptions with traceback
def log_exception(logger, message: str, exc: Exception = None):
    """Log an exception with traceback."""
    if exc:
        logger.exception(f"{message}: {str(exc)}")
    else:
        logger.error(message)