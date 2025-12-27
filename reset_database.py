#!/usr/bin/env python3
"""
Скрипт для полного сброса и пересоздания базы данных
Удаляет все данные и создает структуру заново с загрузкой конфигурации из .env
"""
import asyncio
import sys
import os
from datetime import datetime, timedelta
from decimal import Decimal

# Добавляем текущую директорию в путь для импорта модулей
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from config import config, reload_config
from database.config import Base, AsyncSessionLocal
from database.models import (
    User, Venue, Match, Registration, MatchResult, UserStats,
    RefundRequest, Question, ChatMessage, Notification, SystemLog,
    MatchStatus, RegistrationType, PaymentStatus, RefundStatus,
    QuestionStatus, NotificationStatus
)


async def drop_all_tables():
    """Удаляет все таблицы из базы данных"""
    print("🗑️  Удаление всех таблиц...")
    
    # Создаем движок для подключения к базе (заменяем postgres на localhost для локального подключения)
    db_url = config.database.async_url.replace("@postgres:", "@localhost:")
    engine = create_async_engine(db_url, echo=False)
    
    try:
        async with engine.begin() as conn:
            # Получаем список всех таблиц
            result = await conn.execute(text("""
                SELECT tablename FROM pg_tables 
                WHERE schemaname = 'public'
            """))
            tables = [row[0] for row in result.fetchall()]
            
            if tables:
                print(f"   Найдено таблиц: {len(tables)}")
                
                # Удаляем все таблицы с CASCADE для удаления зависимостей
                for table in tables:
                    await conn.execute(text(f'DROP TABLE IF EXISTS "{table}" CASCADE'))
                    print(f"   ✅ Удалена таблица: {table}")
                
                # Удаляем все enum типы
                result = await conn.execute(text("""
                    SELECT typname FROM pg_type 
                    WHERE typtype = 'e' AND typnamespace = (
                        SELECT oid FROM pg_namespace WHERE nspname = 'public'
                    )
                """))
                enums = [row[0] for row in result.fetchall()]
                
                for enum_name in enums:
                    await conn.execute(text(f'DROP TYPE IF EXISTS "{enum_name}" CASCADE'))
                    print(f"   ✅ Удален enum: {enum_name}")
            else:
                print("   Таблицы не найдены")
                
    except Exception as e:
        print(f"   ❌ Ошибка при удалении таблиц: {e}")
        raise
    finally:
        await engine.dispose()


async def create_all_tables():
    """Создает все таблицы заново"""
    print("🏗️  Создание структуры базы данных...")
    
    # Заменяем postgres на localhost для локального подключения
    db_url = config.database.async_url.replace("@postgres:", "@localhost:")
    engine = create_async_engine(db_url, echo=False)
    
    try:
        async with engine.begin() as conn:
            # Создаем все таблицы
            await conn.run_sync(Base.metadata.create_all)
            print("   ✅ Все таблицы созданы успешно")
            
    except Exception as e:
        print(f"   ❌ Ошибка при создании таблиц: {e}")
        raise
    finally:
        await engine.dispose()


async def create_test_data():
    """Создает тестовые данные"""
    print("📊 Создание тестовых данных...")
    
    # Создаем локальную сессию с правильным URL
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.ext.asyncio import AsyncSession
    
    db_url = config.database.async_url.replace("@postgres:", "@localhost:")
    local_engine = create_async_engine(db_url, echo=False)
    LocalAsyncSessionLocal = sessionmaker(local_engine, class_=AsyncSession, expire_on_commit=False)
    
    async with LocalAsyncSessionLocal() as session:
        try:
            # Создаем админов
            admin_ids = config.telegram.all_admin_ids
            print(f"   Создание админов: {admin_ids}")
            
            for admin_id in admin_ids:
                admin_user = User(
                    telegram_id=admin_id,
                    username=f"admin_{admin_id}",
                    full_name=f"Admin {admin_id}",
                    is_admin=True,
                    in_channel=True,
                    is_active=True
                )
                session.add(admin_user)
                print(f"   ✅ Создан админ: {admin_id}")
            
            # Создаем тестовых пользователей
            test_users = [
                {
                    "telegram_id": 123456789,
                    "username": "test_user1",
                    "full_name": "Иван Иванов",
                    "in_channel": True
                },
                {
                    "telegram_id": 987654321,
                    "username": "test_user2", 
                    "full_name": "Петр Петров",
                    "in_channel": True
                },
                {
                    "telegram_id": 555666777,
                    "username": "test_user3",
                    "full_name": "Сидор Сидоров",
                    "in_channel": False
                }
            ]
            
            for user_data in test_users:
                user = User(**user_data)
                session.add(user)
                print(f"   ✅ Создан пользователь: {user_data['full_name']}")
            
            # Создаем площадки
            venues = [
                {
                    "name": "Стадион Центральный",
                    "address": "ул. Спортивная, 1",
                    "surface_type": "grass",
                    "capacity": 22,
                    "has_showers": True,
                    "has_drinking_water": True,
                    "has_parking": True,
                    "contact_phone": "+7 (999) 123-45-67",
                    "notes": "Основная площадка с натуральным покрытием"
                },
                {
                    "name": "Арена Искусственная",
                    "address": "пр. Футбольный, 15",
                    "surface_type": "artificial_grass",
                    "capacity": 20,
                    "has_showers": True,
                    "has_drinking_water": True,
                    "has_parking": False,
                    "contact_phone": "+7 (999) 765-43-21",
                    "notes": "Современная площадка с искусственным покрытием"
                },
                {
                    "name": "Зал Крытый",
                    "address": "ул. Закрытая, 8",
                    "surface_type": "indoor",
                    "capacity": 12,
                    "has_showers": False,
                    "has_drinking_water": True,
                    "has_parking": True,
                    "contact_phone": "+7 (999) 111-22-33",
                    "notes": "Крытый зал для игры в непогоду"
                }
            ]
            
            for venue_data in venues:
                venue = Venue(**venue_data)
                session.add(venue)
                print(f"   ✅ Создана площадка: {venue_data['name']}")
            
            # Сохраняем изменения
            await session.commit()
            
            # Создаем тестовые матчи
            now = datetime.now()
            
            # Будущий матч 1
            future_date1 = now + timedelta(days=1)
            future_start1 = future_date1.replace(hour=18, minute=0, second=0, microsecond=0)
            future_end1 = future_start1 + timedelta(hours=2)
            
            # Будущий матч 2
            future_date2 = now + timedelta(days=3)
            future_start2 = future_date2.replace(hour=19, minute=0, second=0, microsecond=0)
            future_end2 = future_start2 + timedelta(hours=2)
            
            # Прошедший матч
            past_date = now - timedelta(days=1)
            past_start = past_date.replace(hour=18, minute=0, second=0, microsecond=0)
            past_end = past_start + timedelta(hours=2)
            
            matches = [
                {
                    "date": future_date1,
                    "start_time": future_start1,
                    "end_time": future_end1,
                    "venue_id": 1,
                    "max_players": 20,
                    "price": Decimal("500.00"),
                    "status": MatchStatus.open,
                    "description": "Товарищеский матч на центральном стадионе"
                },
                {
                    "date": future_date2,
                    "start_time": future_start2,
                    "end_time": future_end2,
                    "venue_id": 2,
                    "max_players": 18,
                    "price": Decimal("600.00"),
                    "status": MatchStatus.open,
                    "description": "Вечерняя игра на искусственном покрытии"
                },
                {
                    "date": past_date,
                    "start_time": past_start,
                    "end_time": past_end,
                    "venue_id": 1,
                    "max_players": 22,
                    "price": Decimal("450.00"),
                    "status": MatchStatus.completed,
                    "description": "Завершенный матч (для тестирования истории)"
                }
            ]
            
            for match_data in matches:
                match = Match(**match_data)
                session.add(match)
                print(f"   ✅ Создан матч: {match_data['description'][:50]}...")
            
            await session.commit()
            print("   ✅ Все тестовые данные созданы успешно")
            
        except Exception as e:
            print(f"   ❌ Ошибка при создании тестовых данных: {e}")
            await session.rollback()
            raise
        finally:
            await local_engine.dispose()


async def verify_database():
    """Проверяет корректность созданной базы данных"""
    print("🔍 Проверка базы данных...")
    
    # Создаем локальную сессию с правильным URL
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.ext.asyncio import AsyncSession
    
    db_url = config.database.async_url.replace("@postgres:", "@localhost:")
    local_engine = create_async_engine(db_url, echo=False)
    LocalAsyncSessionLocal = sessionmaker(local_engine, class_=AsyncSession, expire_on_commit=False)
    
    async with LocalAsyncSessionLocal() as session:
        try:
            # Проверяем количество записей в основных таблицах
            from sqlalchemy import select, func
            
            tables_to_check = [
                (User, "пользователей"),
                (Venue, "площадок"),
                (Match, "матчей")
            ]
            
            for model, name in tables_to_check:
                result = await session.execute(select(func.count(model.id)))
                count = result.scalar()
                print(f"   ✅ {name}: {count}")
            
            # Проверяем админов
            result = await session.execute(
                select(User).where(User.is_admin == True)
            )
            admins = result.scalars().all()
            print(f"   ✅ Админов: {len(admins)}")
            for admin in admins:
                print(f"      - {admin.telegram_id} ({admin.full_name})")
            
            # Проверяем конфигурацию
            print(f"   ✅ База данных: {config.database.url}")
            print(f"   ✅ Telegram токен: {'✓' if config.telegram.bot_token else '✗'}")
            print(f"   ✅ YooKassa: {'✓' if config.payment.secret_key else '✗'}")
            
        except Exception as e:
            print(f"   ❌ Ошибка при проверке: {e}")
            raise
        finally:
            await local_engine.dispose()


async def main():
    """Основная функция"""
    print("=" * 60)
    print("🔄 ПОЛНЫЙ СБРОС БАЗЫ ДАННЫХ")
    print("=" * 60)
    
    # Перезагружаем конфигурацию из .env
    print("📋 Загрузка конфигурации из .env...")
    reload_config()
    
    # Заменяем postgres на localhost для локального подключения
    local_db_url = config.database.url.replace("@postgres:", "@localhost:")
    print(f"   ✅ Конфигурация загружена")
    print(f"   📊 База данных: {local_db_url}")
    print(f"   🤖 Telegram токен: {'✓ Настроен' if config.telegram.bot_token else '✗ Не настроен'}")
    print(f"   💳 YooKassa: {'✓ Настроен' if config.payment.secret_key else '✗ Не настроен'}")
    
    try:
        # Подтверждение от пользователя
        print("\n⚠️  ВНИМАНИЕ: Все данные в базе будут удалены!")
        response = input("Продолжить? (yes/no): ").lower().strip()
        
        if response not in ['yes', 'y', 'да', 'д']:
            print("❌ Операция отменена")
            return
        
        print("\n🚀 Начинаем сброс базы данных...")
        
        # Шаг 1: Удаляем все таблицы
        await drop_all_tables()
        
        # Шаг 2: Создаем структуру заново
        await create_all_tables()
        
        # Шаг 3: Создаем тестовые данные
        await create_test_data()
        
        # Шаг 4: Проверяем результат
        await verify_database()
        
        print("\n" + "=" * 60)
        print("✅ БАЗА ДАННЫХ УСПЕШНО ПЕРЕСОЗДАНА!")
        print("=" * 60)
        print("📊 Что было создано:")
        print("   • Все таблицы пересозданы")
        print("   • Админы добавлены из конфигурации")
        print("   • Тестовые пользователи созданы")
        print("   • Тестовые площадки добавлены")
        print("   • Тестовые матчи созданы")
        print("\n🚀 Система готова к работе!")
        
    except Exception as e:
        print(f"\n❌ ОШИБКА: {e}")
        print("💡 Проверьте:")
        print("   • Подключение к базе данных")
        print("   • Правильность настроек в .env")
        print("   • Доступность PostgreSQL")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())