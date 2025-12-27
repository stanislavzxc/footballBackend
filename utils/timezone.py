"""
Утилиты для работы с часовыми поясами
"""
from datetime import datetime, timezone, timedelta
from typing import Optional
import pytz
from config import config

# Московский часовой пояс
MOSCOW_TZ = pytz.timezone('Europe/Moscow')
UTC_TZ = pytz.UTC

def get_moscow_now() -> datetime:
    """Получить текущее время в московском часовом поясе"""
    return datetime.now(MOSCOW_TZ)

def get_utc_now() -> datetime:
    """Получить текущее время в UTC"""
    return datetime.now(UTC_TZ)

def moscow_to_utc(moscow_dt: datetime) -> datetime:
    """Конвертировать московское время в UTC"""
    if moscow_dt.tzinfo is None:
        # Если время без часового пояса, считаем что это московское время
        moscow_dt = MOSCOW_TZ.localize(moscow_dt)
    elif moscow_dt.tzinfo != MOSCOW_TZ:
        # Если время с другим часовым поясом, конвертируем в московское
        moscow_dt = moscow_dt.astimezone(MOSCOW_TZ)
    
    return moscow_dt.astimezone(UTC_TZ)

def utc_to_moscow(utc_dt: datetime) -> datetime:
    """Конвертировать UTC время в московское"""
    if utc_dt.tzinfo is None:
        # Если время без часового пояса, считаем что это UTC
        utc_dt = UTC_TZ.localize(utc_dt)
    elif utc_dt.tzinfo != UTC_TZ:
        # Если время с другим часовым поясом, конвертируем в UTC
        utc_dt = utc_dt.astimezone(UTC_TZ)
    
    return utc_dt.astimezone(MOSCOW_TZ)

def get_app_now() -> datetime:
    """Получить текущее время в часовом поясе приложения"""
    if config.timezone == "Europe/Moscow":
        return get_moscow_now()
    else:
        return get_utc_now()

def format_moscow_time(dt: datetime, format_str: str = "%Y-%m-%d %H:%M:%S") -> str:
    """Форматировать время в московском часовом поясе"""
    if dt.tzinfo is None:
        # Если время без часового пояса, считаем что это UTC
        dt = UTC_TZ.localize(dt)
    
    moscow_dt = dt.astimezone(MOSCOW_TZ)
    return moscow_dt.strftime(format_str)

def parse_moscow_time(time_str: str, format_str: str = "%Y-%m-%d %H:%M:%S") -> datetime:
    """Парсить время как московское и вернуть в UTC для базы данных"""
    # Парсим время без часового пояса
    naive_dt = datetime.strptime(time_str, format_str)
    
    # Считаем что это московское время
    moscow_dt = MOSCOW_TZ.localize(naive_dt)
    
    # Возвращаем в UTC для сохранения в базе данных
    return moscow_dt.astimezone(UTC_TZ).replace(tzinfo=None)

# Для обратной совместимости
def now_moscow() -> datetime:
    """Алиас для get_moscow_now()"""
    return get_moscow_now()

def now_utc() -> datetime:
    """Алиас для get_utc_now()"""
    return get_utc_now()