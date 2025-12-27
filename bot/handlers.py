"""
Telegram Bot handlers for football booking system

This module provides minimal handlers for the Telegram bot:
- /start command for user registration
- /help command to show help information
- Receiving notifications from the system or admin
"""
from aiogram import Dispatcher, Bot
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from aiogram.filters import Command
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from database import AsyncSessionLocal
from database import User, UserStats
from logger import bot_logger

# Mini App URL - должен быть HTTPS URL для Telegram Web App
from config import config
# Используем специальную переменную для mini app URL
MINI_APP_URL = config.telegram.mini_app_url or config.telegram.webhook_url or "http://localhost:3000"

async def start_command(message: Message):
    """
    Handle /start command
    
    This command registers the user if they don't exist.
    """
    try:
        user_data = message.from_user
        telegram_id = user_data.id
        username = user_data.username
        first_name = user_data.first_name or "Unknown"
        
        async with AsyncSessionLocal() as session:
            # Check if user already exists
            result = await session.execute(
                select(User).where(User.telegram_id == telegram_id)
            )
            existing_user = result.scalar_one_or_none()
            
            if not existing_user:
                # Create new user
                new_user = User(
                    telegram_id=telegram_id,
                    username=username,
                    full_name=first_name,
                    in_channel=True
                )
                session.add(new_user)
                
                await session.commit()
                await session.refresh(new_user)
                
                # Create user stats
                user_stats = UserStats(user_id=new_user.id)
                session.add(user_stats)
                
                await session.commit()
                await session.refresh(new_user)
                
                welcome_text = f"Добро пожаловать, {first_name}! ⚽\n\nВы успешно зарегистрированы в системе записи на футбол."
            else:
                welcome_text = f"С возвращением, {first_name}! ⚽"
        
        # Create keyboard with Mini App button
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="⚽ Открыть приложение",
                        web_app=WebAppInfo(url=MINI_APP_URL)
                    )
                ]
            ]
        )
        
        await message.answer(
            text=f"{welcome_text}\n\nНажмите кнопку ниже, чтобы открыть приложение для записи на матчи.",
            reply_markup=keyboard
        )
        
    except Exception as e:
        bot_logger.error(f"Error in start_command: {e}")
        await message.answer(
            "Произошла ошибка при регистрации. Попробуйте позже."
        )

async def help_command(message: Message):
    """
    Handle /help command
    
    Provides basic information about the bot and how to use it.
    """
    help_text = (
        "⚽ <b>Футбольный бот - Справка</b>\n\n"
        "Этот бот предназначен для системы записи на футбольные матчи.\n\n"
        "<b>Основные команды:</b>\n"
        "/start - Начать работу с ботом\n"
        "/help - Показать эту справку\n\n"
        "<b>Функции бота:</b>\n"
        "• Регистрация в системе\n"
        "• Получение уведомлений о матчах\n"
        "• Уведомления об изменениях в записях\n"
        "• Отправка вопросов администратору\n\n"
        "Бот будет присылать вам уведомления о предстоящих матчах и важных событиях.\n\n"
        "Вы можете написать любое сообщение боту - оно будет передано администратору."
    )
    
    # Create keyboard with Mini App button
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚽ Открыть приложение",
                    web_app=WebAppInfo(url=MINI_APP_URL)
                )
            ]
        ]
    )
    
    await message.answer(
        text=help_text,
        reply_markup=keyboard,
        parse_mode="HTML"
    )

async def handle_user_message(message: Message):
    """
    Handle any text message from user (forward to admin as question)
    """
    try:
        user_data = message.from_user
        telegram_id = user_data.id
        username = user_data.username
        first_name = user_data.first_name or "Unknown"
        message_text = message.text
        
        async with AsyncSessionLocal() as session:
            # Find user in database
            result = await session.execute(
                select(User).where(User.telegram_id == telegram_id)
            )
            user = result.scalar_one_or_none()
            
            if not user:
                await message.answer(
                    "Пожалуйста, сначала выполните команду /start для регистрации."
                )
                return
            
            # Save question to database
            from database import Question
            question = Question(
                user_id=user.id,
                question_text=message_text
            )
            session.add(question)
            await session.commit()
            
            # Send confirmation to user
            await message.answer(
                "✅ Ваш вопрос отправлен администратору.\n"
                "Мы ответим вам в ближайшее время!"
            )
            
            # Notify admin about new question
            admin_user_id = config.telegram.admin_user_id
            if admin_user_id:
                try:
                    admin_message = (
                        f"❓ <b>Новый вопрос от пользователя</b>\n\n"
                        f"👤 <b>От:</b> {first_name}"
                        f"{f' (@{username})' if username else ''}\n"
                        f"🆔 <b>ID:</b> {telegram_id}\n\n"
                        f"💬 <b>Вопрос:</b>\n{message_text}\n\n"
                        f"<i>Ответьте через админ-панель веб-приложения</i>"
                    )
                    
                    await message.bot.send_message(
                        chat_id=admin_user_id,
                        text=admin_message,
                        parse_mode="HTML"
                    )
                except Exception as e:
                    bot_logger.error(f"Error sending question to admin: {e}")
            
    except Exception as e:
        bot_logger.error(f"Error handling user message: {e}")
        await message.answer(
            "Произошла ошибка при отправке вопроса. Попробуйте позже."
        )

async def handle_notification(user_telegram_id: int, message_text: str, bot: Bot):
    """
    Send notification to a user
    
    This function is called from the API to send notifications to users.
    """
    try:
        # Create keyboard with Mini App button
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="⚽ Открыть приложение",
                        web_app=WebAppInfo(url=MINI_APP_URL)
                    )
                ]
            ]
        )
        
        await bot.send_message(
            chat_id=user_telegram_id,
            text=message_text,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        return True
    except Exception as e:
        bot_logger.error(f"Error sending notification to user {user_telegram_id}: {e}")
        return False

def setup_handlers(dp: Dispatcher, bot: Bot):
    """
    Register all handlers for the bot
    
    Args:
        dp: Dispatcher instance
        bot: Bot instance
    """
    # Register command handlers
    dp.message.register(start_command, Command(commands=["start"]))
    dp.message.register(help_command, Command(commands=["help"]))
    
    # Register handler for all other text messages (questions to admin)
    dp.message.register(handle_user_message)
    
    bot_logger.info("Bot handlers registered successfully")