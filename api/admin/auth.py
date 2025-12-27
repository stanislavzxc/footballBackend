"""
Аутентификация и авторизация для админ API
"""
from fastapi import APIRouter, Depends, HTTPException, status, Security, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from typing import Optional

from config import config
from database import get_db, User
from exceptions import AuthenticationError, DatabaseError
from logger import api_logger, log_exception

router = APIRouter(tags=["admin-auth"])
security = HTTPBearer(auto_error=False)


async def verify_admin(
    db: AsyncSession = Depends(get_db),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
    x_telegram_user_id: Optional[str] = Header(None)
) -> User:
    """
    Проверка админских прав пользователя
    
    Поддерживает два способа авторизации:
    1. По токену (для внешних запросов)
    2. По Telegram User ID (для Mini App)
    
    Args:
        db: Сессия базы данных
        credentials: JWT токен из заголовка Authorization (опционально)
        x_telegram_user_id: Telegram User ID из заголовка (опционально)
        
    Returns:
        User: Объект администратора
        
    Raises:
        HTTPException: Если авторизация не прошла
    """
    api_logger.debug("Verifying admin access")
    
    try:
        admin = None
        
        # Способ 1: Авторизация по Telegram User ID (для Mini App)
        if x_telegram_user_id:
            try:
                telegram_id = int(x_telegram_user_id)
                api_logger.debug(f"Attempting admin auth by telegram_id: {telegram_id}")
                
                # Проверяем, что это админ из конфигурации
                from config import is_admin_user
                if is_admin_user(telegram_id):
                    stmt = select(User).where(User.telegram_id == telegram_id)
                    result = await db.execute(stmt)
                    admin = result.scalar_one_or_none()
                    
                    if not admin:
                        # Создаем админа если его нет в базе
                        api_logger.info(f"Creating admin user with telegram_id: {telegram_id}")
                        admin = User(
                            telegram_id=telegram_id,
                            username="admin",
                            full_name="Administrator",
                            is_admin=True,
                            in_channel=True
                        )
                        db.add(admin)
                        await db.commit()
                        await db.refresh(admin)
                    elif not admin.is_admin:
                        # Делаем пользователя админом
                        admin.is_admin = True
                        await db.commit()
                        await db.refresh(admin)
                    
                    api_logger.debug(f"Admin authenticated via telegram_id: {admin.id}")
                else:
                    api_logger.warning(f"Telegram ID {telegram_id} is not configured as admin")
                    
            except ValueError:
                api_logger.warning(f"Invalid telegram user id: {x_telegram_user_id}")
        
        # Способ 2: Авторизация по токену (для внешних запросов)
        elif credentials and credentials.credentials:
            try:
                # Проверяем токен из конфигурации
                if credentials.credentials == config.security.admin_token:
                    from config import get_all_admin_ids
                    admin_ids = get_all_admin_ids()
                    if admin_ids:
                        # Ищем любого админа в базе данных
                        stmt = select(User).where(User.telegram_id.in_(admin_ids))
                        result = await db.execute(stmt)
                        admin = result.scalar_one_or_none()
                        
                        if admin:
                            api_logger.debug(f"Admin authenticated via token: {admin.id}")
                        else:
                            api_logger.warning("Admin token valid but no admin users found in database")
                    else:
                        api_logger.warning("Admin token valid but no admin telegram IDs configured")
                else:
                    api_logger.warning("Invalid admin token provided")
            except Exception as e:
                api_logger.warning(f"Error validating token: {str(e)}")
        
        if not admin:
            api_logger.warning("Authentication failed: Invalid token provided")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Authentication failed: Invalid token provided"
            )
        
        if not admin.is_admin:
            api_logger.warning(f"User {admin.telegram_id} is not an admin")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User is not an admin"
            )
        
        api_logger.debug(f"Admin access verified for user {admin.id}")
        return admin
        
    except HTTPException:
        raise
    except Exception as e:
        log_exception(api_logger, "Unexpected error during admin verification", e)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, 
            detail=f"Admin verification failed: {str(e)}"
        )


@router.get("/me")
async def get_current_admin(
    admin: User = Depends(verify_admin)
):
    """Получить информацию о текущем администраторе"""
    return {
        "id": admin.id,
        "username": admin.username,
        "first_name": admin.first_name,
        "last_name": admin.last_name,
        "is_admin": admin.is_admin,
        "created_at": admin.created_at
    }


@router.post("/check-token")
async def check_admin_token(
    admin: User = Depends(verify_admin)
):
    """Проверить валидность админского токена"""
    return {
        "valid": True,
        "admin_id": admin.id,
        "message": "Token is valid"
    }


@router.post("/login-telegram")
async def login_via_telegram(
    request_data: dict,
    db: AsyncSession = Depends(get_db)
):
    """Авторизация админа через Telegram ID"""
    try:
        telegram_id = request_data.get("telegram_id")
        
        if not telegram_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="telegram_id is required"
            )
        
        # Проверяем, что это админ из конфигурации
        from config import is_admin_user
        if not is_admin_user(int(telegram_id)):
            api_logger.warning(f"Unauthorized admin login attempt from telegram_id: {telegram_id}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied"
            )
        
        # Ищем или создаем админа
        stmt = select(User).where(User.telegram_id == int(telegram_id))
        result = await db.execute(stmt)
        admin = result.scalar_one_or_none()
        
        if not admin:
            # Создаем админа
            api_logger.info(f"Creating admin user with telegram_id: {telegram_id}")
            admin = User(
                telegram_id=int(telegram_id),
                username="admin",
                full_name="Administrator",
                is_admin=True,
                in_channel=True
            )
            db.add(admin)
            await db.commit()
            await db.refresh(admin)
        elif not admin.is_admin:
            # Делаем пользователя админом
            admin.is_admin = True
            await db.commit()
            await db.refresh(admin)
        
        # Возвращаем "токен" (на самом деле telegram_id для заголовков)
        return {
            "success": True,
            "admin_id": admin.id,
            "telegram_id": admin.telegram_id,
            "token": str(admin.telegram_id),  # Используем telegram_id как токен
            "message": "Admin authenticated successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        log_exception(api_logger, f"Error during telegram admin login", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Login failed"
        )
