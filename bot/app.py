"""
Telegram Bot application setup and runner

This module provides the FootballBot class for initializing and running the Telegram bot
using aiogram. The bot is designed to be minimal, providing only basic functionality:
- /start command for user registration
- Receiving notifications from the system or admin

The bot serves as a notification system and user registration point.
Mini app functionality will be added later.
"""
import re
import asyncio
from typing import Optional, Dict, Any, List

from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand
from aiogram.fsm.storage.memory import MemoryStorage

from config import config
from logger import bot_logger
from bot.handlers import setup_handlers

class FootballBot:
    """
    Main bot application class
    
    This class initializes and runs a minimal Telegram bot that serves as a notification
    system and user registration point for the Football Booking System.
    """
    
    def __init__(self):
        """Initialize the bot with token validation"""
        self.token = config.telegram.bot_token
        self._validate_token()
        
        self.bot: Optional[Bot] = None
        self.dp: Optional[Dispatcher] = None
        self._is_running = False
        self._retry_count = 0
        self._max_retries = 3
        self._retry_delay = 5  # seconds
    
    def _validate_token(self):
        """Validate the Telegram bot token format"""
        if not self.token:
            bot_logger.error("TELEGRAM_BOT_TOKEN environment variable is missing")
            raise ValueError("TELEGRAM_BOT_TOKEN environment variable is required")
        
       
    def create_application(self) -> Dispatcher:
        """Create and configure the bot application"""
        try:
            # Create bot and dispatcher
            self.bot = Bot(token=self.token)
            self.dp = Dispatcher(storage=MemoryStorage())
            
            # Setup handlers
            setup_handlers(self.dp, self.bot)
            
            bot_logger.info("Bot application created and configured successfully")
            return self.dp
        except Exception as e:
            bot_logger.error(f"Failed to create bot application: {str(e)}")
            raise
    
    async def _register_bot_commands(self):
        """Register bot commands for the command menu"""
        commands = [
            BotCommand(command="start", description="Начать работу с ботом"),
            BotCommand(command="help", description="Показать справку")
        ]
        
        try:
            await self.bot.set_my_commands(commands)
            bot_logger.info("Bot commands registered successfully")
        except Exception as e:
            bot_logger.error(f"Failed to register bot commands: {str(e)}")
    
    async def start_polling(self, drop_pending_updates: bool = True):
        """
        Start bot polling with improved error handling and graceful shutdown
        
        Args:
            drop_pending_updates: Whether to drop pending updates when starting
        """
        if not self.dp or not self.bot:
            self.create_application()
        
        self._is_running = True
        self._retry_count = 0
        
        # Register bot commands
        try:
            await self._register_bot_commands()
        except Exception as e:
            bot_logger.error(f"Failed to register bot commands: {str(e)}")
        
        while self._is_running and self._retry_count < self._max_retries:
            try:
                bot_logger.info("Starting bot polling...")
                
                # Clear webhook before polling
                try:
                    await self.bot.delete_webhook(drop_pending_updates=drop_pending_updates)
                    bot_logger.info("Webhook cleared successfully")
                except Exception as e:
                    bot_logger.warning(f"Failed to clear webhook: {str(e)}")
                
                # Start polling with timeout
                await self.dp.start_polling(
                    self.bot,
                    polling_timeout=30,
                    handle_signals=False  # We handle signals ourselves
                )
                
                # If we get here, polling ended normally
                bot_logger.info("Bot polling ended normally")
                self._is_running = False
                
            except asyncio.CancelledError:
                bot_logger.info("Bot polling was cancelled")
                self._is_running = False
                break
                
            except Exception as e:
                self._retry_count += 1
                error_msg = str(e)
                
                # Check for specific error types
                if "Conflict" in error_msg and "terminated by other" in error_msg:
                    bot_logger.error("Bot conflict: Another instance is running. Stopping.")
                    self._is_running = False
                    break
                elif "Unauthorized" in error_msg:
                    bot_logger.error("Bot token is invalid. Stopping.")
                    self._is_running = False
                    break
                elif "Network" in error_msg or "timeout" in error_msg.lower():
                    bot_logger.warning(f"Network error (attempt {self._retry_count}/{self._max_retries}): {error_msg}")
                else:
                    bot_logger.error(f"Bot polling error (attempt {self._retry_count}/{self._max_retries}): {error_msg}")
                
                if self._retry_count < self._max_retries:
                    bot_logger.info(f"Retrying in {self._retry_delay} seconds...")
                    try:
                        await asyncio.sleep(self._retry_delay)
                    except asyncio.CancelledError:
                        bot_logger.info("Retry cancelled")
                        break
                    # Increase delay for next retry
                    self._retry_delay = min(self._retry_delay * 2, 60)  # Max 60 seconds
                else:
                    bot_logger.error("Maximum retry attempts reached. Bot polling stopped.")
                    self._is_running = False
    
    async def stop(self):
        """Stop the bot gracefully"""
        self._is_running = False
        
        if self.bot:
            try:
                bot_logger.info("Stopping bot...")
                # Close the bot session properly
                await self.bot.session.close()
                bot_logger.info("Bot stopped successfully")
            except Exception as e:
                bot_logger.error(f"Error stopping bot: {str(e)}")

# Global bot instance
bot_instance = None

def get_bot() -> FootballBot:
    """Get or create the global bot instance"""
    global bot_instance
    if bot_instance is None:
        bot_instance = FootballBot()
    return bot_instance

async def start_bot():
    """Start the bot polling"""
    bot = get_bot()
    await bot.start_polling()

if __name__ == "__main__":
    asyncio.run(start_bot())