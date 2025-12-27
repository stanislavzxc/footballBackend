# ⚽ Football Booking System

Система бронирования футбольных матчей с интеграцией Telegram Mini App и платежной системой YooKassa.

## 🚀 Возможности

- **Telegram Mini App** - удобный интерфейс прямо в Telegram
- **Система бронирования** - регистрация на матчи с оплатой
- **Платежи YooKassa** - безопасные онлайн-платежи
- **Админ-панель** - управление матчами, игроками и статистикой
- **Автоматические уведомления** - напоминания о матчах
- **Система возвратов** - автоматическая обработка возвратов

## 🛠 Технологии

- **Backend**: FastAPI + Python 3.12
- **Database**: PostgreSQL + SQLAlchemy
- **Frontend**: React + TypeScript + Vite
- **Bot**: aiogram 3.x
- **Payments**: YooKassa API
- **Deployment**: Docker + Docker Compose + Nginx
- **SSL**: Let's Encrypt

## 🚀 Перезапуск и настройка данных: 


```bash
# 1. Подключитесь к серверу
ssh football@62.217.182.239


# 2. Зайдите в папку проекта
cd footballMiniAPP


# 3. Откройте .env.production и поменяйте нужные данные

# 4. КОМАНДА ДЛЯ ПЕРЕЗАПУСКА СИСТЕМЫ (после обновления данных)
sudo ./scripts/build_and_deploy.sh

# 5. КОМАНДЫ ДЛЯ ОБНОВЛЕНИ СЕРТИФИКАТОВ И ПОСЛЕДУЮЩЕГО ЗАПУСКА (скорее всего не понадобятся, но, если команда выше не работает, попробуйте этот ход действий)

— Настройка серверва
sudo ./scripts/server-setup.sh

— Получение SSL сертификатов

sudo ./scripts/setup-ssl.sh

— Запуск приложения
sudo ./scripts/deploy.sh



