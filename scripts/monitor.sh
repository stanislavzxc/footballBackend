#!/bin/bash

# ⚽ Football Booking System - Monitoring Script

PROJECT_DIR="$(pwd)"

echo "📊 Football Booking System - Статус мониторинга"
echo "================================================"

# Проверка systemd сервиса
echo "🔧 Systemd сервис:"
if systemctl is-active --quiet football-booking; then
    echo "✅ football-booking: АКТИВЕН"
else
    echo "❌ football-booking: НЕ АКТИВЕН"
fi

# Проверка Docker контейнеров
echo ""
echo "🐳 Docker контейнеры:"
cd $PROJECT_DIR
docker-compose -f docker-compose.prod.yml ps

# Проверка health check
echo ""
echo "🏥 Health Check:"
if curl -f -s http://localhost:8000/health > /dev/null; then
    echo "✅ Локальный health check: OK"
else
    echo "❌ Локальный health check: FAILED"
fi

if curl -f -s https://gonafootball.ru/health > /dev/null; then
    echo "✅ Внешний health check: OK"
else
    echo "❌ Внешний health check: FAILED"
fi

# Проверка SSL сертификата
echo ""
echo "🔐 SSL сертификат:"
SSL_EXPIRY=$(echo | openssl s_client -servername gonafootball.ru -connect gonafootball.ru:443 2>/dev/null | openssl x509 -noout -dates | grep notAfter | cut -d= -f2)
if [ ! -z "$SSL_EXPIRY" ]; then
    echo "✅ SSL сертификат действителен до: $SSL_EXPIRY"
else
    echo "❌ Не удалось получить информацию о SSL сертификате"
fi

# Использование ресурсов
echo ""
echo "💻 Использование ресурсов:"
echo "CPU: $(top -bn1 | grep "Cpu(s)" | awk '{print $2}' | cut -d'%' -f1)%"
echo "RAM: $(free | grep Mem | awk '{printf "%.1f%%", $3/$2 * 100.0}')"
echo "Диск: $(df -h / | awk 'NR==2{printf "%s используется из %s (%s)", $3, $2, $5}')"

# Размер логов
echo ""
echo "📝 Размер логов:"
if [ -d "$PROJECT_DIR/logs" ]; then
    LOG_SIZE=$(du -sh $PROJECT_DIR/logs 2>/dev/null | cut -f1)
    echo "Логи приложения: $LOG_SIZE"
fi

NGINX_LOG_SIZE=$(du -sh /var/log/nginx/ 2>/dev/null | cut -f1)
echo "Логи Nginx: $NGINX_LOG_SIZE"

# Последние ошибки
echo ""
echo "🚨 Последние ошибки (за последний час):"
if [ -f "$PROJECT_DIR/logs/error.log" ]; then
    ERROR_COUNT=$(grep "$(date -d '1 hour ago' '+%Y-%m-%d %H')" $PROJECT_DIR/logs/error.log 2>/dev/null | wc -l)
    echo "Ошибки приложения: $ERROR_COUNT"
fi

NGINX_ERROR_COUNT=$(grep "$(date '+%d/%b/%Y:%H')" /var/log/nginx/gonafootball_error.log 2>/dev/null | wc -l)
echo "Ошибки Nginx: $NGINX_ERROR_COUNT"

# Статистика подключений
echo ""
echo "🌐 Статистика подключений (за последний час):"
if [ -f "/var/log/nginx/gonafootball_access.log" ]; then
    REQUESTS_COUNT=$(grep "$(date '+%d/%b/%Y:%H')" /var/log/nginx/gonafootball_access.log 2>/dev/null | wc -l)
    echo "HTTP запросов: $REQUESTS_COUNT"
    
    UNIQUE_IPS=$(grep "$(date '+%d/%b/%Y:%H')" /var/log/nginx/gonafootball_access.log 2>/dev/null | awk '{print $1}' | sort | uniq | wc -l)
    echo "Уникальных IP: $UNIQUE_IPS"
fi

# Размер базы данных
echo ""
echo "🗄️ База данных:"
DB_SIZE=$(docker-compose -f $PROJECT_DIR/docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -c "SELECT pg_size_pretty(pg_database_size('football_booking'));" 2>/dev/null | grep -E '^[[:space:]]*[0-9]' | xargs)
if [ ! -z "$DB_SIZE" ]; then
    echo "Размер БД: $DB_SIZE"
else
    echo "❌ Не удалось получить размер БД"
fi

# Последний бэкап
echo ""
echo "💾 Последний бэкап:"
if [ -d "$PROJECT_DIR/backups" ]; then
    LAST_BACKUP=$(ls -t $PROJECT_DIR/backups/*.gz 2>/dev/null | head -1)
    if [ ! -z "$LAST_BACKUP" ]; then
        BACKUP_DATE=$(stat -c %y "$LAST_BACKUP" | cut -d' ' -f1,2 | cut -d'.' -f1)
        BACKUP_SIZE=$(du -sh "$LAST_BACKUP" | cut -f1)
        echo "✅ $BACKUP_DATE ($BACKUP_SIZE)"
    else
        echo "❌ Бэкапы не найдены"
    fi
else
    echo "❌ Директория бэкапов не найдена"
fi

echo ""
echo "================================================"
echo "📊 Мониторинг завершен: $(date)"

# Если есть критические проблемы, возвращаем код ошибки
if ! systemctl is-active --quiet football-booking || ! curl -f -s http://localhost:8000/health > /dev/null; then
    exit 1
fi