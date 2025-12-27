#!/bin/bash

# ⚽ Football Booking System - SSL Setup Script
# Этот скрипт настраивает SSL сертификаты для домена

set -e

DOMAIN="gonafootball.ru"
EMAIL="admin@gonafootball.ru"  # Замените на ваш email

echo "🔒 Настройка SSL сертификатов для $DOMAIN..."

# Проверяем, что скрипт запущен от root
if [[ $EUID -ne 0 ]]; then
   echo "❌ Этот скрипт должен быть запущен от root (sudo)" 
   exit 1
fi

# Устанавливаем certbot если его нет
if ! command -v certbot &> /dev/null; then
    echo "📦 Устанавливаем certbot..."
    apt update
    apt install -y certbot python3-certbot-nginx
fi

# Создаем директорию для challenge
mkdir -p /var/www/html/.well-known/acme-challenge

# Временно создаем простую конфигурацию nginx для получения сертификата
cat > /etc/nginx/sites-available/temp-gonafootball << EOF
server {
    listen 80;
    server_name $DOMAIN www.$DOMAIN;
    
    location /.well-known/acme-challenge/ {
        root /var/www/html;
    }
    
    location / {
        return 200 'SSL setup in progress...';
        add_header Content-Type text/plain;
    }
}
EOF

# Активируем временную конфигурацию
ln -sf /etc/nginx/sites-available/temp-gonafootball /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
rm -f /etc/nginx/sites-enabled/gonafootball.ru

# Перезагружаем nginx
nginx -t && systemctl reload nginx

# Получаем сертификат
echo "🔐 Получаем SSL сертификат..."
certbot certonly --webroot \
    --webroot-path=/var/www/html \
    --email $EMAIL \
    --agree-tos \
    --no-eff-email \
    -d $DOMAIN \
    -d www.$DOMAIN

# Удаляем временную конфигурацию
rm -f /etc/nginx/sites-enabled/temp-gonafootball

echo "✅ SSL сертификат успешно получен!"
echo "📝 Теперь можно запускать основной деплой скрипт"