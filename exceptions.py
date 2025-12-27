"""
Custom exceptions for the football booking system.
"""
from fastapi import HTTPException, status


class FootballBookingError(Exception):
    """Base exception for all football booking system errors."""
    def __init__(self, message: str = "An error occurred in the football booking system"):
        self.message = message
        super().__init__(self.message)


class ValidationError(FootballBookingError):
    """Exception raised for validation errors."""
    def __init__(self, message: str = "Validation error"):
        super().__init__(message)


class PaymentError(FootballBookingError):
    """Exception raised for payment processing errors."""
    def __init__(self, message: str = "Payment processing error"):
        super().__init__(message)


class RegistrationError(FootballBookingError):
    """Exception raised for registration errors."""
    def __init__(self, message: str = "Registration error"):
        super().__init__(message)


class MatchError(FootballBookingError):
    """Exception raised for match-related errors."""
    def __init__(self, message: str = "Match error"):
        super().__init__(message)


class NotificationError(FootballBookingError):
    """Exception raised for notification errors."""
    def __init__(self, message: str = "Notification error"):
        super().__init__(message)


class AuthenticationError(FootballBookingError):
    """Exception raised for authentication errors."""
    def __init__(self, message: str = "Authentication error"):
        super().__init__(message)


class ResourceNotFoundError(FootballBookingError):
    """Exception raised when a requested resource is not found."""
    def __init__(self, resource_type: str, resource_id: str):
        message = f"{resource_type} with ID {resource_id} not found"
        super().__init__(message)


class DatabaseError(FootballBookingError):
    """Exception raised for database errors."""
    def __init__(self, message: str = "Database error"):
        super().__init__(message)


class ExternalServiceError(FootballBookingError):
    """Exception raised for errors in external services."""
    def __init__(self, service_name: str, message: str = "External service error"):
        self.service_name = service_name
        super().__init__(f"{service_name}: {message}")


class TelegramAPIError(ExternalServiceError):
    """Exception raised for Telegram API errors."""
    def __init__(self, message: str = "Telegram API error"):
        super().__init__("Telegram API", message)


class YookassaAPIError(ExternalServiceError):
    """Exception raised for Yookassa API errors."""
    def __init__(self, message: str = "Yookassa API error"):
        super().__init__("Yookassa API", message)


def http_exception_handler(exc: FootballBookingError) -> HTTPException:
    """Convert custom exceptions to HTTPException."""
    if isinstance(exc, ResourceNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.message
        )
    elif isinstance(exc, ValidationError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=exc.message
        )
    elif isinstance(exc, AuthenticationError):
        return HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=exc.message
        )
    elif isinstance(exc, PaymentError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=exc.message
        )
    elif isinstance(exc, (TelegramAPIError, YookassaAPIError)):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"External service error: {exc.message}"
        )
    else:
        return HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal server error occurred"
        )