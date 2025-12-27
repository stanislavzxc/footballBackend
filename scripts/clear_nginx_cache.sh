#!/bin/bash

echo "🧹 Очистка кэша nginx и браузера..."

# Перезапускаем nginx для применения новых настроек кэширования
echo "🔄 Перезапуск nginx..."
docker-compose restart nginx || systemctl restart nginx || service nginx restart

# Очищаем кэш nginx (если есть)
if [ -d "/var/cache/nginx" ]; then
    echo "🗑️ Очистка кэша nginx..."
    rm -rf /var/cache/nginx/*
fi

echo "✅ Кэш очищен!"
echo ""
echo "📝 Важно: После деплоя пользователям нужно:"
echo "   1. Очистить кэш браузера (Ctrl+Shift+Delete или Cmd+Shift+Delete)"
echo "   2. Или выполнить жесткую перезагрузку (Ctrl+F5 или Cmd+Shift+R)"
echo "   3. Или открыть в режиме инкогнито"
echo ""
echo "🌐 Или можно добавить ?v=$(date +%s) к URL для обхода кэша"

