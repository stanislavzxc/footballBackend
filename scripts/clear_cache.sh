#!/bin/bash

echo "🧹 Очистка кеша логотипа..."

# Генерируем новую дату для cache buster
NEW_DATE=$(date +%Y%m%d)

echo "📝 Обновляем cache buster в logoUtils.ts..."

# Обновляем CACHE_BUSTER в logoUtils.ts
if [[ "$OSTYPE" == "darwin"* ]]; then
    # macOS
    sed -i '' "s/const CACHE_BUSTER = '[0-9]*'/const CACHE_BUSTER = '${NEW_DATE}'/" frontend/src/utils/logoUtils.ts
else
    # Linux
    sed -i "s/const CACHE_BUSTER = '[0-9]*'/const CACHE_BUSTER = '${NEW_DATE}'/" frontend/src/utils/logoUtils.ts
fi

echo "✅ Cache buster обновлен на: ${NEW_DATE}"
echo "🚀 Теперь пересобери и задеплой проект"