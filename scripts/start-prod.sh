#!/bin/bash

# ⚽ Football Booking System - Production Startup Script

set -e

echo "🚀 Starting Football Booking System in production mode..."

# Wait for database to be ready
echo "⏳ Waiting for database connection..."
python -c "
import asyncio
import asyncpg
import os
import time

async def wait_for_db():
    max_retries = 30
    retry_count = 0
    
    while retry_count < max_retries:
        try:
            # Parse DATABASE_URL
            db_url = os.getenv('DATABASE_URL', '')
            if 'postgresql+asyncpg://' in db_url:
                db_url = db_url.replace('postgresql+asyncpg://', 'postgresql://')
            
            conn = await asyncpg.connect(db_url)
            await conn.close()
            print('✅ Database connection successful!')
            return
        except Exception as e:
            retry_count += 1
            print(f'⏳ Database not ready (attempt {retry_count}/{max_retries}): {e}')
            time.sleep(2)
    
    raise Exception('❌ Could not connect to database after 30 attempts')

asyncio.run(wait_for_db())
"

# Run database migrations if needed
echo "🔄 Running database migrations..."
python /app/scripts/init_db.py

# Start the application with gunicorn
echo "🌟 Starting application server..."

# Check if we should run the bot
if [ "$RUN_BOT" = "true" ]; then
    echo "🤖 Bot will be started alongside the web server"
fi

# Try to create log files, fallback to stdout/stderr if failed
if touch /app/logs/access.log /app/logs/error.log 2>/dev/null; then
    echo "📝 Using file logging"
    ACCESS_LOG="/app/logs/access.log"
    ERROR_LOG="/app/logs/error.log"
else
    echo "📝 Using stdout/stderr logging (file logging not available)"
    ACCESS_LOG="-"
    ERROR_LOG="-"
fi

# Production gunicorn configuration
exec gunicorn main:app \
    --bind 0.0.0.0:8000 \
    --workers ${WORKERS:-4} \
    --worker-class uvicorn.workers.UvicornWorker \
    --worker-connections 1000 \
    --max-requests 1000 \
    --max-requests-jitter 100 \
    --timeout 60 \
    --keep-alive 5 \
    --preload \
    --access-logfile "$ACCESS_LOG" \
    --error-logfile "$ERROR_LOG" \
    --log-level info \
    --capture-output \
    --enable-stdio-inheritance