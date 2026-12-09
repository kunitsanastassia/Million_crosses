# Миллион крестиков — Docker

1. Установите Docker и Docker Compose.
2. Скопируйте `.env.example` в `.env` и заполните `VK_GROUP_TOKEN`, `VK_GROUP_ID`, `ADMIN_IDS`.
3. Создайте каталог данных на сервере: `mkdir -p data && sudo chown 10001:10001 data` (контейнер работает от UID 10001). Если переносите существующий счёт, скопируйте прежний `state.json` в `data/state.json` и назначьте ему того же владельца.
4. Запустите: `docker compose up -d --build`
5. Логи: `docker compose logs -f`
6. Остановка: `docker compose down`
7. Перезапуск: `docker compose restart`

Счёт хранится в `./data/state.json` и переживает пересоздание контейнера. Там только `{"total": ...}`.

После обновления кода: `docker compose up -d --build`.
