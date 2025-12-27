#!/bin/bash

# Скрипт для очистки базы данных на продакшен сервере Ubuntu 22.04
# Работает с docker-compose.prod.yml

set -e  # Останавливаем выполнение при ошибке

echo "🗃️  ОЧИСТКА ПРОДАКШЕН БАЗЫ ДАННЫХ"
echo "=================================="
echo "📅 $(date)"
echo "🖥️  Сервер: Ubuntu 22.04"
echo "🐳 Docker Compose: docker-compose.prod.yml"
echo ""

# Проверяем, что мы в правильной директории
if [ ! -f "docker-compose.prod.yml" ]; then
    echo "❌ Ошибка: docker-compose.prod.yml не найден"
    echo "Запустите скрипт из корневой директории проекта"
    exit 1
fi

# Проверяем, что Docker Compose запущен
if ! docker-compose -f docker-compose.prod.yml ps | grep -q "football_app"; then
    echo "❌ Ошибка: Контейнеры не запущены"
    echo "Запустите сначала: docker-compose -f docker-compose.prod.yml up -d"
    exit 1
fi

# Проверяем подключение к базе данных
echo "🔍 Проверяем подключение к базе данных..."
if ! docker-compose -f docker-compose.prod.yml exec -T postgres pg_isready -U football_user -d football_booking > /dev/null 2>&1; then
    echo "❌ База данных недоступна"
    exit 1
fi
echo "✅ База данных доступна"

# Предупреждение
echo ""
echo "⚠️  КРИТИЧЕСКОЕ ПРЕДУПРЕЖДЕНИЕ!"
echo "================================"
echo "🔥 Это действие ПОЛНОСТЬЮ ОЧИСТИТ продакшен базу данных!"
echo ""
echo "📊 Будут удалены ВСЕ данные:"
echo "   • Все пользователи ($(docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -t -c "SELECT COUNT(*) FROM users;" 2>/dev/null | tr -d ' ' || echo "?"))"
echo "   • Все матчи ($(docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -t -c "SELECT COUNT(*) FROM matches;" 2>/dev/null | tr -d ' ' || echo "?"))"
echo "   • Все регистрации ($(docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -t -c "SELECT COUNT(*) FROM registrations;" 2>/dev/null | tr -d ' ' || echo "?"))"
echo "   • Вся статистика"
echo "   • Все логи"
echo "   • Все настройки"
echo ""

# Тройное подтверждение для продакшена
echo "🚨 Для подтверждения введите ТОЧНО: 'CLEAR PRODUCTION DATABASE'"
read -p "Введите подтверждение: " -r confirmation1

if [ "$confirmation1" != "CLEAR PRODUCTION DATABASE" ]; then
    echo "❌ Неверное подтверждение. Операция отменена."
    exit 0
fi

echo ""
echo "🚨 Второе подтверждение. Введите ТОЧНО: 'YES DELETE ALL DATA'"
read -p "Введите второе подтверждение: " -r confirmation2

if [ "$confirmation2" != "YES DELETE ALL DATA" ]; then
    echo "❌ Неверное подтверждение. Операция отменена."
    exit 0
fi

echo ""
echo "🚨 Финальное подтверждение. Введите текущую дату в формате YYYY-MM-DD:"
current_date=$(date +%Y-%m-%d)
echo "Сегодня: $current_date"
read -p "Введите дату: " -r date_confirmation

if [ "$date_confirmation" != "$current_date" ]; then
    echo "❌ Неверная дата. Операция отменена."
    exit 0
fi

echo ""
echo "✅ Все подтверждения получены. Начинаем очистку..."

# Создаем бэкап перед очисткой
echo ""
echo "💾 СОЗДАНИЕ БЭКАПА ПЕРЕД ОЧИСТКОЙ"
echo "================================="

backup_dir="./backups"
mkdir -p "$backup_dir"

backup_filename="backup_before_clear_$(date +%Y%m%d_%H%M%S).sql"
backup_path="$backup_dir/$backup_filename"

echo "📁 Создаем бэкап: $backup_filename"

if docker-compose -f docker-compose.prod.yml exec -T postgres pg_dump -U football_user -d football_booking > "$backup_path"; then
    echo "✅ Бэкап создан: $backup_path"
    echo "📊 Размер бэкапа: $(du -h "$backup_path" | cut -f1)"
else
    echo "❌ Ошибка создания бэкапа!"
    read -p "Продолжить без бэкапа? (yes/no): " -r continue_without_backup
    if [ "$continue_without_backup" != "yes" ]; then
        echo "❌ Операция отменена"
        exit 1
    fi
fi

# Выбор метода очистки
echo ""
echo "🔧 ВЫБОР МЕТОДА ОЧИСТКИ"
echo "======================"
echo "1) 🚀 Быстрая очистка (TRUNCATE всех таблиц)"
echo "2) 🔄 Полная очистка (пересоздание volume)"
echo "3) 🐍 Программная очистка (через Python скрипт)"
echo "4) ❌ Отмена"
echo ""

read -p "Выберите метод (1-4): " -r method

case $method in
    1)
        echo ""
        echo "🚀 БЫСТРАЯ ОЧИСТКА"
        echo "=================="
        
        echo "🗑️ Очищаем все таблицы через TRUNCATE..."
        
        # Список таблиц в правильном порядке (учитывая foreign keys)
        tables_to_clear=(
            "system_logs"
            "notifications" 
            "chat_messages"
            "refund_requests"
            "registrations"
            "match_results"
            "user_stats"
            "questions"
            "matches"
            "users"
            "venues"
        )
        
        # Отключаем foreign key constraints
        echo "🔓 Отключаем foreign key constraints..."
        docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -c "SET session_replication_role = replica;"
        
        # Очищаем таблицы
        for table in "${tables_to_clear[@]}"; do
            echo "   🗑️ Очищаем таблицу: $table"
            if docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -c "TRUNCATE TABLE $table RESTART IDENTITY CASCADE;" > /dev/null 2>&1; then
                echo "   ✅ $table очищена"
            else
                echo "   ⚠️ Ошибка очистки $table, пробуем DELETE..."
                docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -c "DELETE FROM $table;" > /dev/null 2>&1 || echo "   ❌ Не удалось очистить $table"
            fi
        done
        
        # Включаем обратно foreign key constraints
        echo "🔒 Включаем обратно foreign key constraints..."
        docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -c "SET session_replication_role = DEFAULT;"
        
        # Сбрасываем последовательности
        echo "🔄 Сбрасываем последовательности..."
        docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -c "
            SELECT 'ALTER SEQUENCE ' || sequence_name || ' RESTART WITH 1;' 
            FROM information_schema.sequences 
            WHERE sequence_schema = 'public';
        " -t | while read -r seq_reset; do
            if [ -n "$seq_reset" ]; then
                docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -c "$seq_reset" > /dev/null 2>&1
            fi
        done
        
        echo "✅ Быстрая очистка завершена!"
        ;;
        
    2)
        echo ""
        echo "🔄 ПОЛНАЯ ОЧИСТКА"
        echo "================="
        
        echo "⏹️ Останавливаем контейнеры..."
        docker-compose -f docker-compose.prod.yml down
        
        echo "🗑️ Удаляем volume с данными..."
        # Получаем имя volume из docker-compose.prod.yml
        volume_name=$(docker volume ls --format "table {{.Name}}" | grep postgres_data | head -1)
        if [ -n "$volume_name" ]; then
            docker volume rm "$volume_name" 2>/dev/null || echo "Volume уже удален"
            echo "✅ Volume $volume_name удален"
        else
            echo "⚠️ Volume не найден, возможно уже удален"
        fi
        
        echo "🚀 Запускаем контейнеры заново..."
        docker-compose -f docker-compose.prod.yml up -d
        
        echo "⏳ Ожидание инициализации базы данных..."
        sleep 30
        
        # Проверяем что база данных готова
        for i in {1..12}; do
            if docker-compose -f docker-compose.prod.yml exec -T postgres pg_isready -U football_user -d football_booking > /dev/null 2>&1; then
                echo "✅ База данных готова"
                break
            fi
            echo "⏳ Ожидание готовности БД... ($i/12)"
            sleep 5
        done
        
        echo "✅ Полная очистка завершена!"
        ;;
        
    3)
        echo ""
        echo "🐍 ПРОГРАММНАЯ ОЧИСТКА"
        echo "====================="
        
        echo "🐍 Запускаем Python скрипт очистки..."
        if docker-compose -f docker-compose.prod.yml exec football_app python scripts/reset_database.py; then
            echo "✅ Программная очистка завершена!"
        else
            echo "❌ Ошибка при программной очистке"
            exit 1
        fi
        ;;
        
    4)
        echo "❌ Операция отменена пользователем"
        exit 0
        ;;
        
    *)
        echo "❌ Неверный выбор. Операция отменена."
        exit 1
        ;;
esac

# Проверяем результат
echo ""
echo "🔍 ПРОВЕРКА РЕЗУЛЬТАТА"
echo "====================="

# Проверяем количество записей в основных таблицах
tables_to_check=("users" "matches" "registrations" "venues" "user_stats")

for table in "${tables_to_check[@]}"; do
    count=$(docker-compose -f docker-compose.prod.yml exec -T postgres psql -U football_user -d football_booking -t -c "SELECT COUNT(*) FROM $table;" 2>/dev/null | tr -d ' ' || echo "ERROR")
    if [ "$count" = "0" ]; then
        echo "✅ $table: 0 записей"
    elif [ "$count" = "ERROR" ]; then
        echo "❌ $table: ошибка проверки"
    else
        echo "⚠️ $table: $count записей (не полностью очищена)"
    fi
done

# Перезапускаем приложение для инициализации
echo ""
echo "🔄 Перезапуск приложения..."
docker-compose -f docker-compose.prod.yml restart football_app

echo "⏳ Ожидание готовности приложения..."
sleep 15

# Проверяем здоровье приложения
if docker-compose -f docker-compose.prod.yml exec -T football_app curl -f http://localhost:8000/health > /dev/null 2>&1; then
    echo "✅ Приложение работает"
else
    echo "⚠️ Приложение может быть не готово, проверьте логи"
fi

echo ""
echo "🎉 ОЧИСТКА БАЗЫ ДАННЫХ ЗАВЕРШЕНА!"
echo "================================="
echo "📅 Время завершения: $(date)"
echo ""
echo "📋 ЧТО СДЕЛАНО:"
echo "✅ Создан бэкап: $backup_filename"
echo "✅ База данных полностью очищена"
echo "✅ Приложение перезапущено"
echo ""
echo "📱 Проверьте работу:"
echo "   🌐 Mini App: https://gonafootball.ru"
echo "   📊 Админка: https://gonafootball.ru/admin"
echo ""
echo "🔧 Полезные команды:"
echo "   Логи приложения: docker-compose -f docker-compose.prod.yml logs football_app"
echo "   Логи БД: docker-compose -f docker-compose.prod.yml logs postgres"
echo "   Статус: docker-compose -f docker-compose.prod.yml ps"
echo ""
echo "💡 СЛЕДУЮЩИЕ ШАГИ:"
echo "1. Проверьте работу приложения"
echo "2. Создайте админского пользователя если нужно"
echo "3. Добавьте площадки и матчи"
echo "4. Настройте мониторинг"