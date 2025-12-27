#!/bin/bash

# ⚽ Football Booking System - Server Setup Script
# Этот скрипт настраивает Ubuntu 24.04 сервер для деплоя приложения

set -e

echo "🖥️ Настройка Ubuntu 24.04 сервера для Football Booking System..."

# Проверяем, что скрипт запущен от root
if [[ $EUID -ne 0 ]]; then
   echo "❌ Этот скрипт должен быть запущен от root (sudo)" 
   exit 1
fi

# Обновляем систему
echo "🔄 Обновляем систему..."
apt update && apt upgrade -y

# Устанавливаем необходимые пакеты
echo "📦 Устанавливаем необходимые пакеты..."
apt install -y \
    curl \
    wget \
    git \
    unzip \
    software-properties-common \
    apt-transport-https \
    ca-certificates \
    gnupg \
    lsb-release \
    ufw \
    fail2ban \
    htop \
    nano \
    vim

# Настраиваем firewall
echo "🔥 Настраиваем firewall..."
ufw --force reset
ufw default deny incoming
ufw default allow outgoing
ufw allow ssh
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# Настраиваем fail2ban
echo "🛡️ Настраиваем fail2ban..."
systemctl enable fail2ban
systemctl start fail2ban

# Устанавливаем Docker
echo "🐳 Устанавливаем Docker..."
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /usr/share/keyrings/docker-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/docker-archive-keyring.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | tee /etc/apt/sources.list.d/docker.list > /dev/null

apt update
apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# Запускаем Docker
systemctl enable docker
systemctl start docker

# Устанавливаем Docker Compose (standalone)
echo "🔧 Устанавливаем Docker Compose..."
curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
chmod +x /usr/local/bin/docker-compose

# Добавляем текущего пользователя в группу docker
echo "👤 Настраиваем права пользователя..."
usermod -aG docker $SUDO_USER || usermod -aG docker $(whoami)

# Устанавливаем Nginx
echo "🌐 Устанавливаем Nginx..."
apt install -y nginx
systemctl enable nginx
systemctl start nginx

# Настраиваем логирование
echo "📝 Настраиваем логирование..."
mkdir -p /var/log/football-booking

# Настраиваем swap если его нет
echo "💾 Проверяем swap..."
if [ $(swapon --show | wc -l) -eq 0 ]; then
    echo "➕ Создаем swap файл (2GB)..."
    fallocate -l 2G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo '/swapfile none swap sw 0 0' | tee -a /etc/fstab
fi

# Оптимизируем настройки системы
echo "⚡ Оптимизируем настройки системы..."
cat >> /etc/sysctl.conf << EOF

# Football Booking System optimizations
net.core.somaxconn = 65535
net.core.netdev_max_backlog = 5000
net.ipv4.tcp_max_syn_backlog = 65535
net.ipv4.tcp_keepalive_time = 600
net.ipv4.tcp_keepalive_intvl = 60
net.ipv4.tcp_keepalive_probes = 10
vm.swappiness = 10
EOF

sysctl -p

# Настраиваем автоматические обновления безопасности
echo "🔒 Настраиваем автоматические обновления безопасности..."
apt install -y unattended-upgrades
dpkg-reconfigure -plow unattended-upgrades

# Перезапускаем Docker для применения изменений группы
echo "🔄 Перезапускаем Docker..."
systemctl restart docker

# Показываем информацию о системе
echo ""
echo "✅ Настройка сервера завершена!"
echo ""
echo "📊 Информация о системе:"
echo "🖥️ OS: $(lsb_release -d | cut -f2)"
echo "🐳 Docker: $(docker --version)"
echo "🔧 Docker Compose: $(docker-compose --version)"
echo "🌐 Nginx: $(nginx -v 2>&1)"
echo "💾 Память: $(free -h | grep Mem | awk '{print $2}')"
echo "💿 Диск: $(df -h / | tail -1 | awk '{print $4}') свободно"
echo ""
echo "👤 Пользователь добавлен в группу docker"
echo "🔥 Firewall настроен (открыты порты: 22, 80, 443)"
echo "🛡️ Fail2ban активирован"
echo "🔒 Автоматические обновления безопасности включены"
echo ""
echo "🎯 Следующие шаги:"
echo "1. Скачайте код приложения: git clone <repo-url> ~/football-booking"
echo "2. Перейдите в директорию: cd ~/football-booking"
echo "3. Настройте SSL сертификаты: sudo ./scripts/setup-ssl.sh"
echo "4. Запустите деплой: sudo ./scripts/deploy.sh"
echo ""
echo "🎉 Сервер готов к деплою Football Booking System!"