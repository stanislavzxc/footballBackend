#!/usr/bin/env python3
"""
Скрипт для проверки состояния системы Football Booking System
Проверяет подключения, конфигурацию и данные
"""
import asyncio
import sys
import os
from datetime import datetime

# Добавляем текущую директорию в путь для импорта модулей
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import select, func, text
from config import config
from database.models import User, Venue, Match, Registration, MatchResult


async def check_database_connection():
    """Проверяет подключение к базе данных"""
    print("🔌 Проверка подключения к базе данных...")
    
    try:
        # Заменяем postgres на localhost для локального подключения
        db_url = config.database.async_url.replace("@postgres:", "@localhost:")
        engine = create_async_engine(db_url, echo=False)
        
        async with engine.begin() as conn:
            result = await conn.execute(text("SELECT version()"))
            version = result.scalar()
            print(f"   ✅ PostgreSQL подключен: {version[:50]}...")
            
            # Проверяем количество таблиц
            result = await conn.execute(text("""
                SELECT COUNT(*) FROM information_schema.tables 
                WHERE table_schema = 'public'
            """))
            table_count = result.scalar()
            print(f"   ✅ Таблиц в базе: {table_count}")
            
        await engine.dispose()
        return True
        
    except Exception as e:
        print(f"   ❌ Ошибка подключения к БД: {e}")
        return False


async def check_data_integrity():
    """Проверяет целостность данных"""
    print("📊 Проверка данных...")
    
    try:
        # Заменяем postgres на localhost для локального подключения
        db_url = config.database.async_url.replace("@postgres:", "@localhost:")
        engine = create_async_engine(db_url, echo=False)
        
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.ext.asyncio import AsyncSession
        LocalAsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        
        async with LocalAsyncSessionLocal() as session:
            # Проверяем основные таблицы
            tables_data = []
            
            # Пользователи
            result = await session.execute(select(func.count(User.id)))
            user_count = result.scalar()
            tables_data.append(("Пользователи", user_count))
            
            # Админы
            result = await session.execute(select(func.count(User.id)).where(User.is_admin == True))
            admin_count = result.scalar()
            tables_data.append(("Админы", admin_count))
            
            # Площадки
            result = await session.execute(select(func.count(Venue.id)))
            venue_count = result.scalar()
            tables_data.append(("Площадки", venue_count))
            
            # Матчи
            result = await session.execute(select(func.count(Match.id)))
            match_count = result.scalar()
            tables_data.append(("Матчи", match_count))
            
            # Регистрации
            result = await session.execute(select(func.count(Registration.id)))
            registration_count = result.scalar()
            tables_data.append(("Регистрации", registration_count))
            
            # Результаты матчей
            result = await session.execute(select(func.count(MatchResult.id)))
            result_count = result.scalar()
            tables_data.append(("Результаты матчей", result_count))
            
            for table_name, count in tables_data:
                print(f"   ✅ {table_name}: {count}")
            
            # Проверяем админов детально
            result = await session.execute(select(User).where(User.is_admin == True))
            admins = result.scalars().all()
            
            print("   📋 Список админов:")
            for admin in admins:
                print(f"      - ID: {admin.telegram_id}, Имя: {admin.full_name}")
            
            # Проверяем активные матчи
            from database.models import MatchStatus
            result = await session.execute(
                select(Match).where(Match.status == MatchStatus.open)
            )
            active_matches = result.scalars().all()
            
            print(f"   ⚽ Активных матчей: {len(active_matches)}")
            for match in active_matches:
                print(f"      - {match.start_time.strftime('%Y-%m-%d %H:%M')} - {match.description[:50]}...")
        
        await engine.dispose()
        return True
        
    except Exception as e:
        print(f"   ❌ Ошибка проверки данных: {e}")
        return False


def check_configuration():
    """Проверяет конфигурацию системы"""
    print("⚙️  Проверка конфигурации...")
    
    checks = []
    
    # База данных
    if config.database.url:
        checks.append(("База данных URL", "✅", config.database.url.replace("@postgres:", "@localhost:")))
    else:
        checks.append(("База данных URL", "❌", "Не настроен"))
    
    # Telegram
    if config.telegram.bot_token and len(config.telegram.bot_token) > 10:
        token_preview = config.telegram.bot_token[:10] + "..." + config.telegram.bot_token[-5:]
        checks.append(("Telegram токен", "✅", token_preview))
    else:
        checks.append(("Telegram токен", "❌", "Не настроен"))
    
    if config.telegram.webhook_url:
        checks.append(("Webhook URL", "✅", config.telegram.webhook_url))
    else:
        checks.append(("Webhook URL", "⚠️", "Не настроен"))
    
    # YooKassa
    if config.payment.secret_key and config.payment.shop_id:
        key_preview = config.payment.secret_key[:10] + "..." + config.payment.secret_key[-5:]
        checks.append(("YooKassa ключ", "✅", key_preview))
        checks.append(("YooKassa Shop ID", "✅", config.payment.shop_id))
    else:
        checks.append(("YooKassa", "❌", "Не настроен"))
    
    # Админы
    admin_ids = config.telegram.all_admin_ids
    if admin_ids:
        checks.append(("Админы", "✅", f"{len(admin_ids)} админов: {admin_ids}"))
    else:
        checks.append(("Админы", "❌", "Не настроены"))
    
    # Выводим результаты
    for name, status, value in checks:
        print(f"   {status} {name}: {value}")
    
    return all(check[1] == "✅" for check in checks if check[1] != "⚠️")


def check_environment():
    """Проверяет окружение"""
    print("🌍 Проверка окружения...")
    
    # Проверяем .env файл
    env_file = ".env"
    if os.path.exists(env_file):
        print(f"   ✅ Файл {env_file} найден")
        
        # Читаем и показываем основные настройки
        with open(env_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
        important_vars = [
            'DATABASE_URL', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_ADMIN_USER_ID',
            'YOOKASSA_SECRET_KEY', 'YOOKASSA_SHOP_ID', 'ENVIRONMENT'
        ]
        
        for var in important_vars:
            found = False
            for line in lines:
                if line.strip().startswith(f"{var}=") and not line.strip().startswith("#"):
                    value = line.split("=", 1)[1].strip()
                    if var in ['TELEGRAM_BOT_TOKEN', 'YOOKASSA_SECRET_KEY']:
                        # Скрываем секретные данные
                        if len(value) > 10:
                            value = value[:10] + "..." + value[-5:]
                    print(f"   ✅ {var}: {value}")
                    found = True
                    break
            
            if not found:
                print(f"   ❌ {var}: не найден")
    else:
        print(f"   ❌ Файл {env_file} не найден")
    
    # Проверяем Python пакеты
    print("   📦 Проверка зависимостей...")
    required_packages = [
        'sqlalchemy', 'asyncpg', 'fastapi', 'uvicorn', 
        'pydantic', 'python-dotenv', 'aiogram'
    ]
    
    for package in required_packages:
        try:
            __import__(package)
            print(f"      ✅ {package}")
        except ImportError:
            print(f"      ❌ {package} - не установлен")


async def main():
    """Основная функция"""
    print("=" * 60)
    print("🔍 ПРОВЕРКА СИСТЕМЫ FOOTBALL BOOKING")
    print("=" * 60)
    print(f"⏰ Время проверки: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()
    
    all_checks_passed = True
    
    # 1. Проверка окружения
    check_environment()
    print()
    
    # 2. Проверка конфигурации
    config_ok = check_configuration()
    if not config_ok:
        all_checks_passed = False
    print()
    
    # 3. Проверка подключения к БД
    db_ok = await check_database_connection()
    if not db_ok:
        all_checks_passed = False
    print()
    
    # 4. Проверка данных
    if db_ok:
        data_ok = await check_data_integrity()
        if not data_ok:
            all_checks_passed = False
    print()
    
    # Итоговый результат
    print("=" * 60)
    if all_checks_passed:
        print("✅ ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ УСПЕШНО!")
        print("🚀 Система готова к работе")
    else:
        print("❌ ОБНАРУЖЕНЫ ПРОБЛЕМЫ")
        print("💡 Проверьте настройки и исправьте ошибки")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())