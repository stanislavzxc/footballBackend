#!/bin/bash

# ⚽ Football Booking System - Complete Installation Script
# Полная установка системы на Ubuntu 24.04

set -e

DOMAIN="gonafootball.ru"
PROJECT_DIR="$HOME/football-booking"
REPO_URL="https://github.com/your-repo/football-booking.git"  # Замените на ваш репозиторий

echo "🚀 Полная установка Football Booking System на Ubuntu 24.04"
echo "============================================================"

# Проверяем, что скрипт запущен от root
if [[ $EUID -ne 0 ]]; then
   echo "❌ Этот скрипт должен быть запущен от root (sudo)" 
   exit 1
fi

# Проверяем версию Ubuntu
if ! grep -q "Ubuntu 24.04" /etc/os-release; then
    echo "⚠️ Предупреждение: Скрипт тестировался на Ubuntu 24.04"
    read -p "Продолжить установку? (y/N): " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 1
    fi
fi

echo "📋 Информация об установке:"
echo "- Домен: $DOMAIN"
echo "- Директория: $PROJECT_DIR"
echo "- Сервисы: Nginx, Docker, PostgreSQL, SSL"
echo ""

read -p "Начать установку? (y/N): " -n 1 -r
echo
if [[ ! $REPLY =~ ^[Yy]$ ]]; then
    echo "❌ Установка отменена"
    exit 1
fi

# Шаг 1: Клонирование репозитория
echo ""
echo "📥 Шаг 1/4: Клонирование репозитория..."
if [ -d "$PROJECT_DIR" ]; then
    echo "⚠️ Директория $PROJECT_DIR уже существует"
    read -p "Удалить и клонировать заново? (y/N): " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        rm -rf $PROJECT_DIR
    else
        echo "❌ Установка отменена"
        exit 1
    fi
fi

git clone $REPO_URL $PROJECT_DIR
cd $PROJECT_DIR

# Шаг 2: Настройка сервера
echo ""
echo "🖥️ Шаг 2/4: Настройка сервера..."
./scripts/server-setup.sh

# Шаг 3: Настройка SSL
echo ""
echo "🔐 Шаг 3/4: Настройка SSL сертификатов..."
./scripts/setup-ssl.sh

# Шаг 4: Деплой приложения
echo ""
echo "🚀 Шаг 4/4: Деплой приложения..."
./scripts/deploy.sh

# Финальная проверка
echo ""
echo "🔍 Финальная проверка системы..."
sleep 10

# Проверяем все сервисы
ERRORS=0

# Проверка systemd
if ! systemctl is-active --quiet football-booking; then
    echo "❌ Systemd сервис не активен"
    ERRORS=$((ERRORS + 1))
else
    echo "✅ Systemd сервис активен"
fi

# Проверка Docker контейнеров
RUNNING_CONTAINERS=$(docker-compose -f docker-compose.prod.yml ps --services --filter "status=running" | wc -l)
TOTAL_CONTAINERS=$(docker-compose -f docker-compose.prod.yml ps --services | wc -l)

if [ $RUNNING_CONTAINERS -eq $TOTAL_CONTAINERS ]; then
    echo "✅ Все Docker контейнеры запущены ($RUNNING_CONTAINERS/$TOTAL_CONTAINERS)"
else
    echo "❌ Не все контейнеры запущены ($RUNNING_CONTAINERS/$TOTAL_CONTAINERS)"
    ERRORS=$((ERRORS + 1))
fi

# Проверка health check
if curl -f -s http://localhost:8000/health > /dev/null; then
    echo "✅ Локальный health check работает"
else
    echo "❌ Локальный health check не работает"
    ERRORS=$((ERRORS + 1))
fi

if curl -f -s https://$DOMAIN/health > /dev/null; then
    echo "✅ Внешний health check работает"
else
    echo "❌ Внешний health check не работает"
    ERRORS=$((ERRORS + 1))
fi

# Проверка SSL
if echo | openssl s_client -servername $DOMAIN -connect $DOMAIN:443 2>/dev/null | openssl x509 -noout -dates > /dev/null; then
    echo "✅ SSL сертификат работает"
else
    echo "❌ SSL сертификат не работает"
    ERRORS=$((ERRORS + 1))
fi

# Результат установки
echo ""
echo "============================================================"
if [ $ERRORS -eq 0 ]; then
    echo "🎉 УСТАНОВКА ЗАВЕРШЕНА УСПЕШНО!"
    echo ""
    echo "🌐 Ваше приложение доступно по адресу: https://$DOMAIN"
    echo "📊 API документация: https://$DOMAIN/docs"
    echo "🏥 Health check: https://$DOMAIN/health"
    echo ""
    echo "📋 Полезные команды:"
    echo "- Статус: systemctl status football-booking"
    echo "- Логи: docker-compose -f $PROJECT_DIR/docker-compose.prod.yml logs -f"
    echo "- Мониторинг: $PROJECT_DIR/scripts/monitor.sh"
    echo "- Обновление: $PROJECT_DIR/scripts/update.sh"
    echo "- Бэкап: cd $PROJECT_DIR && docker-compose -f docker-compose.prod.yml --profile backup run --rm backup"
    echo ""
    echo "🔧 Автоматически настроено:"
    echo "- ✅ Автозапуск при перезагрузке сервера"
    echo "- ✅ Автоматические бэкапы БД (каждый день в 02:00)"
    echo "- ✅ Health check мониторинг (каждые 5 минут)"
    echo "- ✅ SSL сертификаты с автообновлением"
    echo "- ✅ Firewall и fail2ban защита"
    echo "- ✅ Ротация логов"
    echo ""
    echo "🎯 Система готова к работе!"
    
else
    echo "⚠️ УСТАНОВКА ЗАВЕРШЕНА С ОШИБКАМИ ($ERRORS)"
    echo ""
    echo "🔍 Для диагностики проблем:"
    echo "- Проверьте логи: docker-compose -f $PROJECT_DIR/docker-compose.prod.yml logs"
    echo "- Проверьте статус: systemctl status football-booking"
    echo "- Запустите мониторинг: $PROJECT_DIR/scripts/monitor.sh"
    echo ""
    echo "📞 Если проблемы не решаются, проверьте:"
    echo "- DNS настройки домена $DOMAIN"
    echo "- Открытые порты (80, 443)"
    echo "- Доступность сервера из интернета"
    
    exit 1
fi