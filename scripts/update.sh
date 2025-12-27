#!/bin/bash

# ⚽ Football Booking System - Update Script

set -e

PROJECT_DIR="$(pwd)"
BACKUP_DIR="$PROJECT_DIR/backups"

echo "🔄 Обновление Football Booking System..."

# Проверяем, что скрипт запущен от root
if [[ $EUID -ne 0 ]]; then
   echo "❌ Этот скрипт должен быть запущен от root (sudo)" 
   exit 1
fi

# Переходим в директорию проекта
cd $PROJECT_DIR

# Проверяем статус git
echo "📋 Проверяем обновления..."
git fetch origin

# Проверяем, есть ли обновления
if git status -uno | grep -q "behind"; then
    echo "📦 Найдены обновления, начинаем процесс обновления..."
    
    # Создаем бэкап перед обновлением
    echo "💾 Создаем бэкап перед обновлением..."
    docker-compose -f docker-compose.prod.yml --profile backup run --rm backup || echo "⚠️ Бэкап не удался, продолжаем..."
    
    # Сохраняем текущую версию
    CURRENT_COMMIT=$(git rev-parse HEAD)
    echo "📌 Текущая версия: $CURRENT_COMMIT"
    
    # Обновляем код
    echo "⬇️ Загружаем обновления..."
    git pull origin main
    
    NEW_COMMIT=$(git rev-parse HEAD)
    echo "📌 Новая версия: $NEW_COMMIT"
    
    # Показываем изменения
    echo "📝 Изменения:"
    git log --oneline $CURRENT_COMMIT..$NEW_COMMIT
    
    # Проверяем, изменились ли зависимости
    if git diff $CURRENT_COMMIT..$NEW_COMMIT --name-only | grep -q "requirements.txt\|package.json"; then
        echo "📦 Обнаружены изменения в зависимостях, пересобираем образы..."
        REBUILD_IMAGES=true
    else
        REBUILD_IMAGES=false
    fi
    
    # Останавливаем сервисы
    echo "🛑 Останавливаем сервисы..."
    docker-compose -f docker-compose.prod.yml down
    
    # Пересобираем образы если нужно
    if [ "$REBUILD_IMAGES" = true ]; then
        echo "🔨 Пересобираем Docker образы..."
        docker-compose -f docker-compose.prod.yml build --no-cache
    fi
    
    # Запускаем сервисы
    echo "🚀 Запускаем обновленные сервисы..."
    docker-compose -f docker-compose.prod.yml up -d
    
    # Ждем запуска
    echo "⏳ Ждем запуска приложения..."
    sleep 30
    
    # Проверяем health check
    echo "🏥 Проверяем работоспособность..."
    for i in {1..10}; do
        if curl -f http://localhost:8000/health > /dev/null 2>&1; then
            echo "✅ Приложение успешно обновлено и запущено!"
            break
        else
            echo "⏳ Ждем запуска приложения... ($i/10)"
            sleep 10
        fi
        
        if [ $i -eq 10 ]; then
            echo "❌ Приложение не запустилось после обновления!"
            echo "🔄 Откатываемся к предыдущей версии..."
            
            # Откат к предыдущей версии
            git reset --hard $CURRENT_COMMIT
            docker-compose -f docker-compose.prod.yml down
            docker-compose -f docker-compose.prod.yml up -d
            
            echo "⚠️ Откат выполнен. Проверьте логи для диагностики проблемы."
            exit 1
        fi
    done
    
    # Очищаем старые образы
    echo "🧹 Очищаем старые Docker образы..."
    docker image prune -f
    
    # Показываем статус
    echo "📊 Статус сервисов после обновления:"
    docker-compose -f docker-compose.prod.yml ps
    
    echo ""
    echo "✅ Обновление завершено успешно!"
    echo "🌐 Приложение доступно: https://gonafootball.ru"
    echo "📋 Версия: $NEW_COMMIT"
    
else
    echo "✅ Приложение уже обновлено до последней версии"
    
    # Проверяем работоспособность
    if curl -f http://localhost:8000/health > /dev/null 2>&1; then
        echo "🏥 Приложение работает корректно"
    else
        echo "⚠️ Приложение не отвечает, попробуйте перезапустить:"
        echo "sudo systemctl restart football-booking"
    fi
fi

echo ""
echo "🎉 Процесс обновления завершен!"