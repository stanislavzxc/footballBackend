"""
Улучшенная система безопасности для защиты от различных атак
"""
import re
import html
import hashlib
import secrets
import time
from typing import Optional, Dict, List, Any
from collections import defaultdict
from fastapi import Request, HTTPException, status
from fastapi.security import HTTPBearer
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
import bleach

from logger import api_logger
from config import config


# ============================================================================
# 1. ЗАЩИТА ОТ SQL-ИНЪЕКЦИЙ
# ============================================================================

class SQLInjectionProtection:
    """Защита от SQL-инъекций через валидацию и санитизацию входных данных"""
    
    # Опасные SQL паттерны
    SQL_INJECTION_PATTERNS = [
        r"(\b(SELECT|INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|EXEC|EXECUTE|UNION|SCRIPT)\b)",
        r"(--|#|/\*|\*/)",
        r"(\b(OR|AND)\s+\d+\s*=\s*\d+)",
        r"('|(\\')|(;)|(\|)|(\*)|(%)|(\[)|(\]))",
        r"(\b(CHAR|CHR|ASCII|SUBSTRING|CAST|CONVERT)\s*\()",
        r"(xp_|sp_)",
        r"(\b(LOAD_FILE|INTO\s+OUTFILE|INTO\s+DUMPFILE)\b)",
    ]
    
    @classmethod
    def validate_input(cls, value: Any, field_name: str = "input") -> Any:
        """
        Валидация входных данных на наличие SQL-инъекций
        
        Args:
            value: Значение для проверки
            field_name: Имя поля для логирования
            
        Returns:
            Очищенное значение
            
        Raises:
            HTTPException: Если обнаружена попытка SQL-инъекции
        """
        if value is None:
            return None
        
        # Преобразуем в строку для проверки
        str_value = str(value)
        
        # Проверяем каждый паттерн
        for pattern in cls.SQL_INJECTION_PATTERNS:
            if re.search(pattern, str_value, re.IGNORECASE):
                api_logger.warning(
                    f"SQL injection attempt detected in {field_name}: {str_value[:100]}"
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid input detected in {field_name}"
                )
        
        return value
    
    @classmethod
    def sanitize_string(cls, value: str, max_length: Optional[int] = None) -> str:
        """
        Санитизация строковых значений
        
        Args:
            value: Строка для санитизации
            max_length: Максимальная длина
            
        Returns:
            Очищенная строка
        """
        if not value:
            return ""
        
        # Удаляем нулевые байты
        value = value.replace('\x00', '')
        
        # Ограничиваем длину
        if max_length and len(value) > max_length:
            value = value[:max_length]
        
        # Удаляем опасные символы
        value = re.sub(r'[<>"\']', '', value)
        
        return value.strip()


# ============================================================================
# 2. ЗАЩИТА ОТ DDoS АТАК
# ============================================================================

class DDoSProtection:
    """Улучшенная защита от DDoS атак"""
    
    def __init__(self):
        # Rate limiting хранилище: IP -> {count, window_start, blocked_until}
        self.rate_limits: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "count": 0,
            "window_start": time.time(),
            "blocked_until": 0,
            "violations": 0
        })
        
        # Конфигурация
        self.window_size = 60  # секунд
        self.max_requests = config.security.rate_limit_per_minute
        self.max_violations = 5  # После 5 нарушений - блокировка на час
        self.block_duration = 3600  # 1 час
        
        # Очистка старых записей каждые 5 минут
        self.last_cleanup = time.time()
        self.cleanup_interval = 300
    
    def check_rate_limit(self, client_ip: str, path: str) -> bool:
        """
        Проверка rate limit для IP адреса
        
        Args:
            client_ip: IP адрес клиента
            path: Путь запроса
            
        Returns:
            True если запрос разрешен, False если заблокирован
            
        Raises:
            HTTPException: Если превышен лимит
        """
        current_time = time.time()
        
        # Периодическая очистка старых записей
        if current_time - self.last_cleanup > self.cleanup_interval:
            self._cleanup_old_records(current_time)
            self.last_cleanup = current_time
        
        # Проверяем блокировку
        ip_data = self.rate_limits[client_ip]
        if ip_data["blocked_until"] > current_time:
            remaining = int(ip_data["blocked_until"] - current_time)
            api_logger.warning(
                f"Blocked IP {client_ip} attempted access. "
                f"Block expires in {remaining} seconds"
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"IP temporarily blocked. Try again in {remaining} seconds.",
                headers={"Retry-After": str(remaining)}
            )
        
        # Сбрасываем блокировку если время истекло
        if ip_data["blocked_until"] > 0 and ip_data["blocked_until"] <= current_time:
            ip_data["blocked_until"] = 0
            ip_data["violations"] = 0
        
        # Проверяем окно времени
        if current_time - ip_data["window_start"] > self.window_size:
            # Новое окно
            ip_data["count"] = 1
            ip_data["window_start"] = current_time
            return True
        
        # Увеличиваем счетчик
        ip_data["count"] += 1
        
        # Проверяем лимит
        if ip_data["count"] > self.max_requests:
            ip_data["violations"] += 1
            
            # Блокируем если слишком много нарушений
            if ip_data["violations"] >= self.max_violations:
                ip_data["blocked_until"] = current_time + self.block_duration
                api_logger.warning(
                    f"IP {client_ip} blocked for {self.block_duration} seconds "
                    f"due to {ip_data['violations']} violations"
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="IP temporarily blocked due to excessive requests",
                    headers={"Retry-After": str(self.block_duration)}
                )
            
            api_logger.warning(
                f"Rate limit exceeded for IP {client_ip} on path {path}. "
                f"Count: {ip_data['count']}, Violations: {ip_data['violations']}"
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please try again later.",
                headers={"Retry-After": str(self.window_size)}
            )
        
        return True
    
    def _cleanup_old_records(self, current_time: float):
        """Очистка старых записей rate limiting"""
        keys_to_remove = []
        for ip, data in self.rate_limits.items():
            # Удаляем записи старше 1 часа без активности
            if (current_time - data["window_start"] > 3600 and 
                data["blocked_until"] < current_time):
                keys_to_remove.append(ip)
        
        for ip in keys_to_remove:
            del self.rate_limits[ip]


# Глобальный экземпляр защиты от DDoS
ddos_protection = DDoSProtection()


# ============================================================================
# 3. ЗАЩИТА ОТ XSS (МЕЖСАЙТОВЫЙ СКРИПТИНГ)
# ============================================================================

class XSSProtection:
    """Защита от XSS атак"""
    
    # Разрешенные HTML теги (минимальный набор)
    ALLOWED_TAGS = ['p', 'br', 'strong', 'em', 'u', 'a']
    ALLOWED_ATTRIBUTES = {
        'a': ['href', 'title']
    }
    
    @classmethod
    def sanitize_html(cls, html_content: str) -> str:
        """
        Санитизация HTML контента от XSS
        
        Args:
            html_content: HTML контент для очистки
            
        Returns:
            Очищенный HTML
        """
        if not html_content:
            return ""
        
        # Используем bleach для очистки HTML
        cleaned = bleach.clean(
            html_content,
            tags=cls.ALLOWED_TAGS,
            attributes=cls.ALLOWED_ATTRIBUTES,
            strip=True
        )
        
        return cleaned
    
    @classmethod
    def sanitize_text(cls, text: str) -> str:
        """
        Экранирование текста для безопасного отображения
        
        Args:
            text: Текст для экранирования
            
        Returns:
            Экранированный текст
        """
        if not text:
            return ""
        
        return html.escape(text)
    
    @classmethod
    def validate_no_script(cls, value: str, field_name: str = "input") -> str:
        """
        Проверка на наличие JavaScript кода
        
        Args:
            value: Значение для проверки
            field_name: Имя поля
            
        Returns:
            Очищенное значение
            
        Raises:
            HTTPException: Если обнаружен JavaScript код
        """
        if not value:
            return ""
        
        # Паттерны JavaScript
        js_patterns = [
            r'<script[^>]*>.*?</script>',
            r'javascript:',
            r'on\w+\s*=',
            r'<iframe[^>]*>',
            r'<object[^>]*>',
            r'<embed[^>]*>',
            r'eval\s*\(',
            r'expression\s*\(',
        ]
        
        for pattern in js_patterns:
            if re.search(pattern, value, re.IGNORECASE | re.DOTALL):
                api_logger.warning(
                    f"XSS attempt detected in {field_name}: {value[:100]}"
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Potentially dangerous content detected in {field_name}"
                )
        
        return value


# ============================================================================
# 4. ЗАЩИТА ОТ CSRF (МЕЖСАЙТОВАЯ ПОДДЕЛКА ЗАПРОСА)
# ============================================================================

class CSRFProtection:
    """Защита от CSRF атак"""
    
    def __init__(self):
        # Хранилище CSRF токенов: session_id -> token
        self.tokens: Dict[str, str] = {}
        self.token_expiry: Dict[str, float] = {}
        self.token_ttl = 3600  # 1 час
    
    def generate_token(self, session_id: str) -> str:
        """
        Генерация CSRF токена
        
        Args:
            session_id: ID сессии
            
        Returns:
            CSRF токен
        """
        token = secrets.token_urlsafe(32)
        self.tokens[session_id] = token
        self.token_expiry[session_id] = time.time() + self.token_ttl
        return token
    
    def validate_token(self, session_id: str, token: str) -> bool:
        """
        Валидация CSRF токена
        
        Args:
            session_id: ID сессии
            token: CSRF токен
            
        Returns:
            True если токен валиден
        """
        if session_id not in self.tokens:
            return False
        
        # Проверяем срок действия
        if session_id in self.token_expiry:
            if time.time() > self.token_expiry[session_id]:
                # Токен истек
                del self.tokens[session_id]
                del self.token_expiry[session_id]
                return False
        
        return self.tokens.get(session_id) == token
    
    def check_csrf(self, request: Request) -> bool:
        """
        Проверка CSRF защиты для запроса
        
        Args:
            request: FastAPI Request объект
            
        Returns:
            True если запрос безопасен
            
        Raises:
            HTTPException: Если CSRF проверка не прошла
        """
        # GET, HEAD, OPTIONS запросы не требуют CSRF защиты
        if request.method in ["GET", "HEAD", "OPTIONS"]:
            return True
        
        # Получаем Origin и Referer
        origin = request.headers.get("Origin")
        referer = request.headers.get("Referer")
        
        # Проверяем Origin
        if origin:
            # Разрешенные домены
            allowed_origins = config.security.cors_origins
            if allowed_origins and "*" not in allowed_origins:
                origin_host = origin.replace("https://", "").replace("http://", "").split("/")[0]
                is_allowed = any(
                    allowed.replace("https://", "").replace("http://", "").split("/")[0] == origin_host
                    for allowed in allowed_origins
                )
                if not is_allowed:
                    api_logger.warning(f"CSRF: Invalid Origin header: {origin}")
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Invalid origin"
                    )
        
        # Проверяем Referer
        if referer:
            allowed_origins = config.security.cors_origins
            if allowed_origins and "*" not in allowed_origins:
                referer_host = referer.replace("https://", "").replace("http://", "").split("/")[0]
                is_allowed = any(
                    allowed.replace("https://", "").replace("http://", "").split("/")[0] == referer_host
                    for allowed in allowed_origins
                )
                if not is_allowed:
                    api_logger.warning(f"CSRF: Invalid Referer header: {referer}")
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Invalid referer"
                    )
        
        return True


# Глобальный экземпляр CSRF защиты
csrf_protection = CSRFProtection()


# ============================================================================
# MIDDLEWARE ДЛЯ БЕЗОПАСНОСТИ
# ============================================================================

class SecurityMiddleware(BaseHTTPMiddleware):
    """Middleware для применения всех мер безопасности"""
    
    async def dispatch(self, request: Request, call_next):
        # Получаем IP адрес клиента
        client_ip = request.client.host
        if "x-forwarded-for" in request.headers:
            # Берем первый IP из цепочки прокси
            client_ip = request.headers["x-forwarded-for"].split(",")[0].strip()
        
        # 1. Проверка DDoS защиты
        try:
            ddos_protection.check_rate_limit(client_ip, str(request.url.path))
        except HTTPException:
            raise
        
        # 2. Проверка CSRF (только для изменяющих запросов)
        if request.method in ["POST", "PUT", "PATCH", "DELETE"]:
            try:
                csrf_protection.check_csrf(request)
            except HTTPException:
                raise
        
        # 3. Добавляем security headers
        response = await call_next(request)
        
        # Security headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        
        # Content Security Policy
        # Swagger UI загружается с CDN jsDelivr, поэтому явно разрешаем этот домен.
        # Также разрешаем Google Fonts (fonts.googleapis.com / fonts.gstatic.com) для корректной загрузки шрифтов.
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://telegram.org https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "img-src 'self' data: https: https://cdn.jsdelivr.net; "
            "font-src 'self' data: https://cdn.jsdelivr.net https://fonts.gstatic.com; "
            "connect-src 'self' https://api.telegram.org https://yookassa.ru https://cdn.jsdelivr.net; "
            "frame-src 'self' https://telegram.org; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none';"
        )
        response.headers["Content-Security-Policy"] = csp
        
        # Strict Transport Security (только для HTTPS)
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
        
        return response


# ============================================================================
# УТИЛИТЫ ДЛЯ ВАЛИДАЦИИ
# ============================================================================

def validate_and_sanitize_input(value: Any, field_name: str = "input", 
                                max_length: Optional[int] = None,
                                allow_html: bool = False) -> str:
    """
    Комплексная валидация и санитизация входных данных
    
    Args:
        value: Значение для валидации
        field_name: Имя поля
        max_length: Максимальная длина
        allow_html: Разрешить HTML
        
    Returns:
        Очищенное значение
    """
    if value is None:
        return ""
    
    # Преобразуем в строку
    str_value = str(value)
    
    # Проверка SQL-инъекций
    SQLInjectionProtection.validate_input(str_value, field_name)
    
    # Проверка XSS
    if not allow_html:
        str_value = XSSProtection.validate_no_script(str_value, field_name)
        str_value = XSSProtection.sanitize_text(str_value)
    else:
        str_value = XSSProtection.sanitize_html(str_value)
    
    # Ограничение длины
    if max_length and len(str_value) > max_length:
        str_value = str_value[:max_length]
    
    return str_value.strip()

