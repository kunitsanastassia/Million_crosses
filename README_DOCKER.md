# Миллион крестиков — Docker

1. Установите Docker и Docker Compose.
2. Скопируйте `.env.example` в `.env` и заполните `VK_GROUP_TOKEN`, `VK_GROUP_ID`, `ADMIN_IDS`.
3. Запустите: `docker compose up -d --build`
4. Логи: `docker compose logs -f`
5. Остановка: `docker compose down`
6. Перезапуск: `docker compose restart`

Счёт хранится в `./data/state.json` и переживает пересоздание контейнера. Там только `{"total": ...}`.

После обновления кода: `docker compose up -d --build`.
