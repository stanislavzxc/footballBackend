#!/bin/bash

# ⚽ Football Booking System - Database Backup Script

set -e

BACKUP_DIR="/backups"
DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="football_booking_backup_$DATE.sql"
DB_HOST="postgres"
DB_NAME="football_booking"
DB_USER="football_user"

echo "📦 Starting database backup..."

# Create backup directory if it doesn't exist
mkdir -p $BACKUP_DIR

# Create database backup
docker compose exec -i football_postgres pg_dump -h $DB_HOST -U $DB_USER -d $DB_NAME > "$BACKUP_DIR/$BACKUP_FILE"

# Compress the backup
gzip "$BACKUP_DIR/$BACKUP_FILE"

echo "✅ Backup created: $BACKUP_FILE.gz"

# Keep only last 7 days of backups
find $BACKUP_DIR -name "football_booking_backup_*.sql.gz" -mtime +7 -delete

echo "🧹 Old backups cleaned up"
echo "📦 Backup completed successfully!"