"""
Middleware for handling exceptions and authentication in FastAPI.
"""
from fastapi import Request, HTTPException, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import os
import time
from typing import Dict, Callable, Any

from exceptions import (
    FootballBookingError, 
    ResourceNotFoundError, 
    ValidationError, 
    AuthenticationError,
    PaymentError,
    TelegramAPIError,
    YookassaAPIError
)
from logger import api_logger, log_exception

# Security scheme for bearer token authentication
security = HTTPBearer()

# Rate limiting configuration
RATE_LIMIT_WINDOW = 60  # seconds
RATE_LIMIT_MAX_REQUESTS = 100  # requests per window
rate_limit_store: Dict[str, Dict[str, Any]] = {}  # ip -> {count, window_start}


async def admin_required(request: Request, credentials: HTTPAuthorizationCredentials = None):
    """Middleware to check if user is admin"""
    if not credentials:
        api_logger.warning("Authentication failed: No credentials provided")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    token = credentials.credentials
    admin_token = os.getenv("ADMIN_TOKEN")
    
    if not admin_token or token != admin_token:
        api_logger.warning(f"Authentication failed: Invalid token provided")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return True


async def rate_limiter(request: Request):
    """Rate limiting middleware"""
    client_ip = request.client.host
    current_time = time.time()
    
    # Initialize or reset window if needed
    if client_ip not in rate_limit_store or current_time - rate_limit_store[client_ip]["window_start"] > RATE_LIMIT_WINDOW:
        rate_limit_store[client_ip] = {
            "count": 1,
            "window_start": current_time
        }
        return
    
    # Increment request count
    rate_limit_store[client_ip]["count"] += 1
    
    # Check if limit exceeded
    if rate_limit_store[client_ip]["count"] > RATE_LIMIT_MAX_REQUESTS:
        api_logger.warning(f"Rate limit exceeded for IP: {client_ip}")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please try again later."
        )


async def exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Global exception handler for FastAPI"""
    if isinstance(exc, HTTPException):
        # FastAPI's built-in exceptions already have status_code and detail
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail}
        )
    
    # Map custom exceptions to appropriate HTTP responses
    if isinstance(exc, ResourceNotFoundError):
        api_logger.warning(f"Resource not found: {exc.message}")
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": exc.message}
        )
    
    elif isinstance(exc, ValidationError):
        api_logger.warning(f"Validation error: {exc.message}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": exc.message}
        )
    
    elif isinstance(exc, AuthenticationError):
        api_logger.warning(f"Authentication error: {exc.message}")
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": exc.message},
            headers={"WWW-Authenticate": "Bearer"}
        )
    
    elif isinstance(exc, PaymentError):
        api_logger.error(f"Payment error: {exc.message}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": exc.message}
        )
    
    elif isinstance(exc, (TelegramAPIError, YookassaAPIError)):
        api_logger.error(f"External service error: {exc.message}")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": f"External service error: {exc.message}"}
        )
    
    elif isinstance(exc, FootballBookingError):
        api_logger.error(f"Application error: {exc.message}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": exc.message}
        )
    
    # Unhandled exceptions
    log_exception(api_logger, f"Unhandled exception: {str(exc)}", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal server error occurred"}
    )


def setup_middleware(app):
    """Setup middleware for the FastAPI application"""
    
    @app.middleware("http")
    async def middleware(request: Request, call_next: Callable):
        # Apply rate limiting
        try:
            await rate_limiter(request)
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail}
            )
        
        # Process the request and catch any exceptions
        try:
            response = await call_next(request)
            return response
        except Exception as exc:
            return await exception_handler(request, exc)
