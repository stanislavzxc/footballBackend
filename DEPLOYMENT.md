# 🚀 Быстрый деплой Football Booking System на Ubuntu 24.04

## Краткая инструкция

### 1. Подготовка сервера (5 минут)

```bash
# Подключитесь к серверу
ssh root@your-server-ip

# Скачайте код
git clone <repository-url> /opt/football-booking
cd /opt/football-booking

# Настройте сервер
sudo ./scripts/server-setup.sh
```

### 2. Настройка SSL (2 минуты)

```bash
# Получите SSL сертификаты
sudo ./scripts/setup-ssl.sh
```

### 3. Деплой приложения (3 минуты)

```bash
# Запустите деплой
sudo ./scripts/deploy.sh
```

### 4. Проверка (1 минута)

```bash
# Проверьте статус
curl https://gonafootball.ru/health
systemctl status football-booking
```

**Готово!** Приложение доступно по адресу: https://gonafootball.ru

---

## Что происходит автоматически

### server-setup.sh
- ✅ Обновляет Ubuntu 24.04
- ✅ Устанавливает Docker + Docker Compose
- ✅ Устанавливает Nginx
- ✅ Создает пользователя `football`
- ✅ Настраивает firewall (22, 80, 443)
- ✅ Настраивает fail2ban
- ✅ Создает swap (2GB)
- ✅ Оптимизирует систему

### setup-ssl.sh
- ✅ Устанавливает certbot
- ✅ Получает SSL сертификаты для gonafootball.ru
- ✅ Настраивает Nginx с SSL
- ✅ Настраивает автообновление сертификатов

### deploy.sh
- ✅ Останавливает старые контейнеры
- ✅ Создает бэкап БД
- ✅ Собирает Docker образы
- ✅ Запускает сервисы (app, postgres, nginx)
- ✅ Настраивает systemd автозапуск
- ✅ Настраивает автобэкапы (02:00 каждый день)
- ✅ Настраивает health check (каждые 5 минут)

---

## Управление после деплоя

### Основные команды

```bash
# Перезапуск
sudo systemctl restart football-booking

# Статус
systemctl status football-booking

# Логи
docker-compose -f /opt/football-booking/docker-compose.prod.yml logs -f app

# Бэкап
cd /opt/football-booking
docker-compose -f docker-compose.prod.yml --profile backup run --rm backup

# Обновление
cd /opt/football-booking
git pull
sudo ./scripts/deploy.sh
```

### Мониторинг

```bash
# Health check
curl https://gonafootball.ru/health

# Статус контейнеров
docker-compose -f /opt/football-booking/docker-compose.prod.yml ps

# Использование ресурсов
docker stats

# Логи системы
tail -f /var/log/football-booking/health.log
```

---

## Структура файлов

```
/opt/football-booking/          # Основная директория
├── docker-compose.prod.yml     # Продакшн конфигурация
├── nginx/nginx.conf           # Nginx конфигурация
├── scripts/                   # Скрипты деплоя
├── logs/                      # Логи приложения
├── backups/                   # Бэкапы БД
└── .env                       # Переменные окружения

/etc/nginx/sites-enabled/      # Nginx конфиги
/etc/letsencrypt/             # SSL сертификаты
/var/log/football-booking/    # Системные логи
```

---

## Безопасность

### Автоматически настроено:
- 🔥 **Firewall**: только 22, 80, 443 порты
- 🛡️ **Fail2ban**: защита от брутфорса
- 🔐 **SSL**: Let's Encrypt сертификаты
- 🚫 **Rate limiting**: защита API
- 👤 **Непривилегированные контейнеры**
- 🔒 **Локальный доступ к БД**

### Рекомендации:
- Смените пароль root
- Настройте SSH ключи
- Отключите SSH доступ по паролю
- Настройте мониторинг

---

## Troubleshooting

### Проблема: Сервис не запускается
```bash
# Проверьте логи
docker-compose -f /opt/football-booking/docker-compose.prod.yml logs app

# Проверьте статус
systemctl status football-booking

# Перезапустите
sudo systemctl restart football-booking
```

### Проблема: SSL не работает
```bash
# Проверьте сертификаты
sudo certbot certificates

# Обновите сертификаты
sudo certbot renew

# Перезапустите nginx
sudo systemctl reload nginx
```

### Проблема: База данных недоступна
```bash
# Проверьте контейнер postgres
docker-compose -f /opt/football-booking/docker-compose.prod.yml logs postgres

# Проверьте подключение
docker-compose -f /opt/football-booking/docker-compose.prod.yml exec postgres pg_isready -U football_user
```

### Проблема: Нет места на диске
```bash
# Очистите старые образы
docker system prune -a

# Очистите логи
sudo truncate -s 0 /opt/football-booking/logs/*.log

# Удалите старые бэкапы
find /opt/football-booking/backups/ -name "*.gz" -mtime +7 -delete
```

---

## Контакты

- **Health Check**: https://gonafootball.ru/health
- **API Docs**: https://gonafootball.ru/docs
- **Логи**: `/opt/football-booking/logs/`
- **Конфиги**: `/opt/football-booking/`

**Время деплоя**: ~10 минут  
**Требования**: Ubuntu 24.04, 2GB RAM, 20GB диск