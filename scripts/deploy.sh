#!/bin/bash

# ⚽ Football Booking System - Deployment Script
# Этот скрипт автоматизирует процесс деплоя приложения

set -e

PROJECT_DIR="$(pwd)"
BACKUP_DIR="$PROJECT_DIR/backups"
SERVICE_NAME="football-booking"

echo "🚀 Начинаем деплой Football Booking System..."

# Проверяем, что скрипт запущен от root
if [[ $EUID -ne 0 ]]; then
   echo "❌ Этот скрипт должен быть запущен от root (sudo)" 
   exit 1
fi

# Создаем директории
echo "📁 Создаем необходимые директории..."
mkdir -p $BACKUP_DIR
mkdir -p logs
chmod 755 logs
# Создаем файлы логов с правильными правами для контейнера (UID 1000)
touch logs/access.log logs/error.log
chmod 666 logs/access.log logs/error.log
# Устанавливаем владельца для контейнера (UID 1000)
sudo chown -R 1000:1000 logs
sudo mkdir -p /var/log/football-booking
sudo chown $USER:$USER /var/log/football-booking

# Используем продакшн конфигурацию
if [ -f ".env.production" ]; then
    echo "🔧 Используем продакшн конфигурацию..."
    cp .env.production .env
fi

# Останавливаем старые контейнеры если они запущены
echo "🛑 Останавливаем старые контейнеры..."
docker-compose -f docker-compose.prod.yml down || true

# Создаем бэкап базы данных если она существует
if docker volume ls | grep -q football_postgres_data; then
    echo "💾 Создаем бэкап базы данных..."
    docker-compose -f docker-compose.prod.yml --profile backup run --rm backup || echo "⚠️ Бэкап не удался, продолжаем..."
fi

# Собираем новые образы
echo "🔨 Собираем Docker образы..."
docker-compose -f docker-compose.prod.yml build --no-cache

# Запускаем сервисы
echo "🌟 Запускаем сервисы..."
docker-compose -f docker-compose.prod.yml up -d

# Ждем запуска приложения
echo "⏳ Ждем запуска приложения..."
sleep 30

# Проверяем статус сервисов
echo "🔍 Проверяем статус сервисов..."
docker-compose -f docker-compose.prod.yml ps

# Проверяем health check
echo "🏥 Проверяем health check..."
for i in {1..10}; do
    if curl -f http://localhost:8000/health > /dev/null 2>&1; then
        echo "✅ Приложение успешно запущено!"
        break
    else
        echo "⏳ Ждем запуска приложения... ($i/10)"
        sleep 10
    fi
    
    if [ $i -eq 10 ]; then
        echo "❌ Приложение не запустилось в течение 100 секунд"
        echo "📋 Логи приложения:"
        docker-compose -f docker-compose.prod.yml logs app
        exit 1
    fi
done

# Проверяем nginx после настройки
echo "🌐 Проверяем nginx..."
if curl -f http://localhost/health > /dev/null 2>&1; then
    echo "✅ Nginx успешно настроен!"
else
    echo "⚠️ Nginx может потребовать SSL сертификаты для полной работы"
fi

# Настраиваем systemd сервис для автозапуска
echo "⚙️ Настраиваем systemd сервис..."
cat > /etc/systemd/system/$SERVICE_NAME.service << EOF
[Unit]
Description=Football Booking System
Requires=docker.service nginx.service
After=docker.service nginx.service

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=$PROJECT_DIR
User=$USER
Group=$USER
ExecStart=/usr/bin/docker-compose -f docker-compose.prod.yml up -d
ExecStop=/usr/bin/docker-compose -f docker-compose.prod.yml down
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable $SERVICE_NAME

# Настраиваем ротацию логов
echo "📝 Настраиваем ротацию логов..."
cat > /etc/logrotate.d/football-booking << EOF
$PROJECT_DIR/logs/*.log {
    daily
    missingok
    rotate 30
    compress
    delaycompress
    notifempty
    create 644 1000 1000
    postrotate
        docker-compose -f $PROJECT_DIR/docker-compose.prod.yml restart app
    endscript
}
EOF

# Настраиваем nginx
echo "🌐 Настраиваем nginx..."

# Останавливаем nginx для безопасного обновления конфигурации
systemctl stop nginx

# Удаляем все старые конфигурации
echo "🗑️ Удаляем старые конфигурации..."
rm -f /etc/nginx/sites-available/gonafootball.ru
rm -f /etc/nginx/sites-available/football-booking
rm -f /etc/nginx/sites-enabled/gonafootball.ru
rm -f /etc/nginx/sites-enabled/football-booking
rm -f /etc/nginx/sites-enabled/default

# Копируем новую конфигурацию
echo "📝 Устанавливаем новую конфигурацию..."
cp nginx/nginx.conf /etc/nginx/sites-available/gonafootball.ru
ln -sf /etc/nginx/sites-available/gonafootball.ru /etc/nginx/sites-enabled/

# Проверяем конфигурацию nginx
echo "🔍 Проверяем конфигурацию nginx..."
if nginx -t; then
    echo "✅ Конфигурация nginx корректна"
    # Запускаем nginx
    systemctl start nginx
    echo "✅ Nginx запущен"
else
    echo "❌ Ошибка в конфигурации nginx!"
    echo "📋 Показываем детали ошибки:"
    nginx -t
    echo ""
    echo "🔍 Содержимое проблемной конфигурации:"
    cat /etc/nginx/sites-available/gonafootball.ru | head -50
    exit 1
fi

# Настраиваем cron для бэкапов
echo "⏰ Настраиваем автоматические бэкапы..."
(crontab -l 2>/dev/null; echo "0 2 * * * cd $PROJECT_DIR && docker-compose -f docker-compose.prod.yml --profile backup run --rm backup") | crontab -

# Настраиваем мониторинг
echo "📊 Настраиваем мониторинг..."
sudo tee /usr/local/bin/football-health-check > /dev/null << EOF
#!/bin/bash
if ! curl -f http://localhost:8000/health > /dev/null 2>&1; then
    echo "\$(date): Football Booking System health check failed" >> /var/log/football-booking/health.log
    systemctl restart football-booking
fi
EOF

sudo chmod +x /usr/local/bin/football-health-check
(crontab -l 2>/dev/null; echo "*/5 * * * * /usr/local/bin/football-health-check") | crontab -

echo "✅ Деплой завершен успешно!"
echo ""
echo "🌐 Приложение доступно по адресу: https://gonafootball.ru"
echo "📊 Статус сервисов: docker-compose -f docker-compose.prod.yml ps"
echo "📋 Логи приложения: docker-compose -f docker-compose.prod.yml logs -f app"
echo "🌐 Логи nginx: tail -f /var/log/nginx/gonafootball_*.log"
echo "💾 Бэкапы создаются автоматически каждый день в 02:00"
echo "🔍 Health check выполняется каждые 5 минут"
echo ""
echo "🎨 Фронтенд собирается автоматически во время сборки Docker образа"
echo "📱 Telegram Mini App будет доступен после настройки бота"
echo ""
if [ ! -f "/etc/letsencrypt/live/gonafootball.ru/fullchain.pem" ]; then
    echo "⚠️  SSL сертификаты не найдены!"
    echo "🔒 Запустите: sudo ./scripts/setup-ssl.sh для получения SSL сертификатов"
    echo ""
fi
echo "🎉 Football Booking System успешно развернут!"