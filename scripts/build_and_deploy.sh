#!/bin/bash

echo "🚀 Сборка и деплой Football Mini App"
echo "=================================="

# Определяем корень проекта (для cron)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

# Остановить контейнеры
echo "1️⃣ Остановка контейнеров..."
docker-compose down

# Очистка старых образов
echo "2️⃣ Очистка старых образов..."
docker system prune -f

sh ./scripts/clear_cache.sh
# Сборка новых образов
echo "3️⃣ Сборка новых образов..."
docker-compose build --no-cache

# Запуск контейнеров
echo "4️⃣ Запуск контейнеров..."
docker-compose up -d

# Ожидание запуска
echo "5️⃣ Ожидание запуска сервисов..."
sleep 15

# Проверка статуса
echo "6️⃣ Проверка статуса..."
docker-compose ps

# Очистка кэша nginx
echo "7️⃣ Очистка кэша..."
if [ -d "/var/cache/nginx" ]; then
    sudo rm -rf /var/cache/nginx/* || echo "⚠️ Не удалось очистить кэш nginx"
fi

# Настройка cron-задачи для автоматических бэкапов каждые 2 часа
echo "8️⃣ Настройка cron для автобэкапов..."
CRON_CMD="0 */2 * * * /bin/bash \"${PROJECT_ROOT}/scripts/backup.sh\" >> \"${PROJECT_ROOT}/logs/backup_cron.log\" 2>&1"

# Удаляем старые записи с backup.sh и добавляем актуальную
(crontab -l 2>/dev/null | grep -v "scripts/backup.sh" ; echo "${CRON_CMD}") | crontab -

echo "🕒 Cron-задача установлена: ${CRON_CMD}"

echo ""
echo "✅ Деплой завершен!"
echo "📱 Mini App доступно по адресу: https://gonafootball.ru"
echo ""
echo "⚠️ ВАЖНО: После деплоя пользователям нужно:"
echo "   1. Очистить кэш браузера (Ctrl+Shift+Delete или Cmd+Shift+Delete)"
echo "   2. Или выполнить жесткую перезагрузку (Ctrl+F5 или Cmd+Shift+R)"
echo "   3. Или открыть в режиме инкогнито"
echo ""
echo "🔧 Для очистки кэша на сервере запустите:"
echo "   ./scripts/clear_nginx_cache.sh"