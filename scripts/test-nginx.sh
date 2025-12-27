#!/bin/bash

# ⚽ Football Booking System - Nginx Configuration Test
# Этот скрипт тестирует конфигурацию nginx

set -e

echo "🔍 Тестирование конфигурации nginx..."

# Проверяем, что скрипт запущен от root
if [[ $EUID -ne 0 ]]; then
   echo "❌ Этот скрипт должен быть запущен от root (sudo)" 
   exit 1
fi

# Создаем временную копию конфигурации
TEMP_CONFIG="/tmp/gonafootball-nginx-test.conf"
cp nginx/nginx.conf "$TEMP_CONFIG"

echo "📝 Тестируем конфигурацию..."

# Тестируем конфигурацию
if nginx -t -c "$TEMP_CONFIG" 2>/dev/null; then
    echo "✅ Конфигурация nginx корректна!"
else
    echo "❌ Ошибка в конфигурации nginx:"
    nginx -t -c "$TEMP_CONFIG"
    rm -f "$TEMP_CONFIG"
    exit 1
fi

# Удаляем временный файл
rm -f "$TEMP_CONFIG"

echo "🎉 Тест конфигурации nginx завершен успешно!"