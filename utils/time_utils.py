"""
Простые утилиты для работы с московским временем
"""
from datetime import datetime, timedelta
import pytz

MOSCOW_TZ = pytz.timezone('Europe/Moscow')

def get_moscow_time() -> datetime:
    """Получить текущее московское время"""
    return datetime.now(MOSCOW_TZ)

def moscow_to_utc_naive(moscow_dt: datetime) -> datetime:
    """Конвертировать московское время в UTC без timezone info (для БД)"""
    if moscow_dt.tzinfo is None:
        # Если время без часового пояса, считаем что это московское время
        moscow_dt = MOSCOW_TZ.localize(moscow_dt)
    
    utc_dt = moscow_dt.astimezone(pytz.UTC)
    return utc_dt.replace(tzinfo=None)

def utc_naive_to_moscow(utc_dt: datetime) -> datetime:
    """Конвертировать UTC время (без timezone) в московское"""
    if utc_dt.tzinfo is None:
        utc_dt = pytz.UTC.localize(utc_dt)
    
    return utc_dt.astimezone(MOSCOW_TZ)

def format_moscow_time(utc_dt: datetime) -> str:
    """Форматировать UTC время как московское для отображения"""
    moscow_dt = utc_naive_to_moscow(utc_dt)
    return moscow_dt.strftime("%d.%m.%Y %H:%M")

def log_time() -> str:
    """Получить текущее время для логов в московском часовом поясе"""
    return get_moscow_time().strftime("%Y-%m-%d %H:%M:%S MSK")