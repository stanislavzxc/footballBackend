"""
Football Booking System - Main Application
Система бронирования футбольных матчей
"""
import asyncio
import signal
import sys
import uvicorn
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from config import config
from api.middleware import setup_middleware
from api.security import SecurityMiddleware
from exceptions import FootballBookingError
from logger import api_logger, log_exception, db_logger
from database import engine

async def initialize_database():
    """Инициализация базы данных с созданием таблиц"""
    try:
        from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
        from sqlalchemy import select
        
        # Получаем URL базы данных
        database_url = config.database.url
        api_logger.info(f"Connecting to database: {database_url.split('@')[1] if '@' in database_url else 'hidden'}")
        
        # Создаем движок для инициализации
        init_engine = create_async_engine(
            database_url,
            echo=False,
            pool_size=5,
            max_overflow=10
        )
        
        # Импортируем модели для создания таблиц
        try:
            from database.models import Base, Venue
            api_logger.info("✅ Models imported successfully")
        except ImportError as e:
            api_logger.error(f"❌ Failed to import models: {e}")
            raise
        
        # Создаем все таблицы
        async with init_engine.begin() as conn:
            api_logger.info("Creating tables based on SQLAlchemy models...")
            await conn.run_sync(Base.metadata.create_all)
            api_logger.info("✅ All tables created successfully!")
        
        # Создаем тестовые данные если их нет
        async with AsyncSession(init_engine) as session:
            # Проверяем, есть ли уже площадки
            result = await session.execute(select(Venue))
            existing_venues = result.scalars().all()
            
            if not existing_venues:
                api_logger.info("Creating test venue...")
                
                # Создаем тестовую площадку
                test_venue = Venue(
                    name="Тестовая площадка",
                    address="ул. Тестовая, 1",
                    surface_type="artificial_grass",
                    has_showers=True,
                    has_drinking_water=True,
                    has_parking=True
                )
                
                session.add(test_venue)
                await session.commit()
                api_logger.info("✅ Test venue created!")
            else:
                api_logger.info("Venues already exist, skipping creation")
        
        # Закрываем движок инициализации
        await init_engine.dispose()
        
    except Exception as e:
        api_logger.error(f"❌ Database initialization error: {e}")
        raise

# Global shutdown event
_shutdown_event = asyncio.Event()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifespan context manager for FastAPI application
    Handles startup and shutdown events
    """
    # Startup
    api_logger.info("Starting Football Booking System API")
    
    # Validate configuration
    try:
        _ = config.database.url
        _ = config.telegram.bot_token
        api_logger.info(f"Configuration loaded successfully for environment: {config.environment}")
    except Exception as e:
        api_logger.error(f"Configuration validation failed: {str(e)}")
        sys.exit(1)
    
    # Database initialization
    try:
        api_logger.info("Initializing database...")
        await initialize_database()
        api_logger.info("✅ Database initialized successfully")
    except Exception as e:
        api_logger.error(f"❌ Database initialization failed: {str(e)}")
        sys.exit(1)
    
    # YooKassa initialization
    try:
        api_logger.info("Initializing YooKassa configuration...")
        from yookassa import Configuration
        from config import get_yookassa_secret_key, get_yookassa_shop_id
        
        secret_key = get_yookassa_secret_key()
        shop_id = get_yookassa_shop_id()
        
        if secret_key and shop_id:
            Configuration.account_id = str(shop_id)
            Configuration.secret_key = str(secret_key)
            api_logger.info(f"✅ YooKassa configured successfully with account_id: {shop_id}")
        else:
            api_logger.warning("⚠️ YooKassa credentials not configured - payment functionality will be limited")
            api_logger.warning(f"Secret key present: {bool(secret_key)}, Shop ID: {shop_id}")
    except Exception as e:
        api_logger.error(f"❌ YooKassa initialization failed: {str(e)}")
        # Don't exit here, as payment functionality is optional for development
    
    # Bot initialization
    bot_task = None
    bot = None
    if config.server.run_bot:
        try:
            api_logger.info("🤖 Starting Telegram bot...")
            from bot.app import get_bot
            
            bot = get_bot()
            bot.create_application()
            
            # Start bot in background task
            async def run_bot():
                try:
                    await bot.start_polling()
                except Exception as e:
                    api_logger.error(f"❌ Bot error: {str(e)}")
            
            bot_task = asyncio.create_task(run_bot())
            api_logger.info("✅ Telegram bot started successfully!")
            
        except Exception as e:
            api_logger.error(f"❌ Failed to start Telegram bot: {str(e)}")
            # Don't exit here, API can work without bot
    else:
        api_logger.info("🤖 Bot disabled in configuration")
    
    # Фоновая очистка отключена - пользователи сами проверяют оплату
    cleanup_task = None
    api_logger.info("✅ Background payment monitoring disabled")
    
    # Yield control to FastAPI
    yield
    
    # Shutdown
    api_logger.info("Shutting down Football Booking System API")
    
    # Stop bot if it was started
    if bot_task and not bot_task.done():
        api_logger.info("🤖 Stopping Telegram bot...")
        bot_task.cancel()
        try:
            await bot_task
        except asyncio.CancelledError:
            pass
        
        # Also stop the bot instance
        if bot:
            try:
                await bot.stop()
            except Exception as e:
                api_logger.error(f"Error stopping bot: {e}")
        
        api_logger.info("✅ Telegram bot stopped")
    
    # Фоновые задачи отключены
    api_logger.info("✅ No background tasks to stop")
    
    # Set shutdown event
    _shutdown_event.set()
    
    # Close database connections
    try:
        await engine.dispose()
        db_logger.info("Database connections closed")
    except Exception as e:
        db_logger.error(f"Error closing database connections: {str(e)}")
    
    api_logger.info("Cleanup completed")

# Create FastAPI application
app = FastAPI(
    title="Football Booking System API",
    description="Backend API for football match booking system",
    version="2.0.0",
    lifespan=lifespan,
)

# Configure CORS
cors_origins = list(config.security.cors_origins or [])

# Гарантируем, что локальная разработка всегда работает:
# добавим localhost/127.0.0.1, если явно не указан wildcard "*"
if "*" not in cors_origins:
    local_origins = {
        "http://localhost",
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:8000",
        "http://127.0.0.1",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
    }
    cors_origins = list(set(cors_origins) | local_origins)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add security middleware (должен быть после CORS)
app.add_middleware(SecurityMiddleware)

# Setup custom middleware
setup_middleware(app)

# Exception handlers
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = []
    for error in exc.errors():
        error_msg = f"{error.get('loc', [''])[0]}: {error.get('msg', 'Validation error')}"
        errors.append(error_msg)
    
    error_detail = "; ".join(errors)
    api_logger.warning(f"Validation error: {error_detail}")
    
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": error_detail}
    )

@app.exception_handler(FootballBookingError)
async def football_booking_exception_handler(request: Request, exc: FootballBookingError):
    log_exception(api_logger, f"Application error: {exc.message}", exc)
    
    return JSONResponse(
        status_code=exc.status_code if hasattr(exc, 'status_code') else status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": exc.message}
    )

@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    log_exception(api_logger, f"Unhandled exception: {str(exc)}", exc)
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal server error occurred"}
    )

# Include routers
from api import api_router
app.include_router(api_router, prefix="/api")

# Health check endpoint
@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "Football Booking System API"}

# Static files and SPA routing
frontend_dist_path = os.path.join(os.path.dirname(__file__), "frontend", "dist")
if os.path.exists(frontend_dist_path):
    app.mount("/static", StaticFiles(directory=frontend_dist_path), name="static")
    
    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        # Skip API routes - they should be handled by FastAPI routers
        if full_path.startswith(('api/', 'admin/', 'health', 'docs', 'openapi.json')):
            # This should not be reached if routers are working correctly
            api_logger.warning(f"API route {full_path} reached catch-all handler")
            raise HTTPException(status_code=404, detail="API endpoint not found")
        
        # Serve static files
        file_path = os.path.join(frontend_dist_path, full_path)
        if os.path.isfile(file_path):
            return FileResponse(file_path)
        
        # Fallback to index.html for SPA routing
        index_path = os.path.join(frontend_dist_path, "index.html")
        return FileResponse(index_path) if os.path.exists(index_path) else {"message": "Frontend not built"}
else:
    @app.get("/")
    async def root():
        return {"message": "Football Booking System API - Frontend not built"}

def setup_signal_handlers():
    """Setup graceful shutdown signal handlers"""
    def handle_exit_signal(sig, frame):
        api_logger.info(f"Received exit signal {sig}")
        _shutdown_event.set()
    
    signal.signal(signal.SIGINT, handle_exit_signal)
    signal.signal(signal.SIGTERM, handle_exit_signal)

async def run_bot_only():
    """Run only the Telegram bot"""
    from bot.app import get_bot
    
    api_logger.info("Starting Telegram bot only")
    
    bot = get_bot()
    bot.create_application()
    
    # Setup signal handlers
    setup_signal_handlers()
    
    try:
        await bot.start_polling()
    except Exception as e:
        api_logger.error(f"Bot error: {str(e)}")
    finally:
        await bot.stop()

def run_api_only():
    """Run only the FastAPI server"""
    api_logger.info("Starting FastAPI server only")
    
    setup_signal_handlers()
    
    uvicorn.run(
        "main:app",
        host=config.server.host,
        port=config.server.port,
        reload=config.server.reload,
        log_level=config.logging.level.lower(),
        workers=config.server.workers if not config.server.reload else 1
    )

async def run_both():
    """Run both API and bot in separate tasks"""
    api_logger.info("Starting both FastAPI server and Telegram bot")
    
    from bot.app import get_bot
    
    # Setup signal handlers
    setup_signal_handlers()
    
    # Create bot
    bot = get_bot()
    bot.create_application()
    
    # Create server config
    server_config = uvicorn.Config(
        app="main:app",
        host=config.server.host,
        port=config.server.port,
        log_level=config.logging.level.lower()
    )
    server = uvicorn.Server(config=server_config)
    
    # Create tasks
    async def run_server():
        try:
            await server.serve()
        except Exception as e:
            api_logger.error(f"Server error: {str(e)}")
            _shutdown_event.set()
    
    async def run_bot():
        try:
            await bot.start_polling()
        except Exception as e:
            api_logger.error(f"Bot error: {str(e)}")
            _shutdown_event.set()
        finally:
            await bot.stop()
    
    # Start both tasks
    server_task = asyncio.create_task(run_server())
    bot_task = asyncio.create_task(run_bot())
    
    # Wait for shutdown signal or task completion
    try:
        done, pending = await asyncio.wait(
            [server_task, bot_task, asyncio.create_task(_shutdown_event.wait())],
            return_when=asyncio.FIRST_COMPLETED
        )
        
        # Cancel pending tasks
        for task in pending:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
                
    except KeyboardInterrupt:
        api_logger.info("Received keyboard interrupt")
    finally:
        # Cleanup
        if not server_task.done():
            server_task.cancel()
        if not bot_task.done():
            bot_task.cancel()
        
        await bot.stop()

def main():
    """Main entry point with proper mode selection"""
    
    # Log startup configuration
    api_logger.info(f"Starting application with configuration:")
    api_logger.info(f"- Environment: {config.environment}")
    api_logger.info(f"- Host: {config.server.host}")
    api_logger.info(f"- Port: {config.server.port}")
    api_logger.info(f"- Run bot: {config.server.run_bot}")
    api_logger.info(f"- Debug: {config.debug}")
    
    # Check for explicit mode from environment
    mode = os.getenv('APP_MODE', 'auto')
    
    if mode == 'bot':
        # Run only bot
        asyncio.run(run_bot_only())
    elif mode == 'api':
        # Run only API
        run_api_only()
    elif config.server.run_bot:
        # Run both (default when RUN_BOT=true)
        asyncio.run(run_both())
    else:
        # Run only API (default when RUN_BOT=false)
        run_api_only()

if __name__ == "__main__":
    import os
    main()