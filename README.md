# Сервис бронирования переговорок

Асинхронный backend собран на FastAPI, PostgreSQL, SQLAlchemy 2.x, asyncpg и Alembic. Ядро описано контрактом `openapi.yaml`. Индивидуальная доработка — очередь ожидания на занятое время (`POST /api/v1/waitlist`).

## Запуск

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps
```

API: `http://localhost:8000/api/v1`; документация: `http://localhost:8000/docs`.
При запуске контейнера применяются миграции. Первые пользователи заводятся автоматически:
`alice/alice-secret`, `bob/bob-secret`, `admin/admin-secret`. Эти учётные записи тестовые.

## Тесты

Приёмочные тесты по условиям задания:

```bash
BASE_URL=http://localhost:8000/api/v1 CALENDAR_STUB_URL=http://localhost:9000 pytest tests/acceptance -v
```

Реальный интернет-календарь не использует ни один тест: compose поднимает локальную заглушку. Чтобы работать локально без Docker, поставьте зависимости из `requirements.txt`, заполните `.env` и поднимите PostgreSQL вместе с `stub_calendar`.

### Пример запроса

```bash
TOKEN=\$(curl -s http://localhost:8000/api/v1/auth/token \
  -H 'Content-Type: application/json' \
  -d '{"username":"alice","password":"alice-secret"}' | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

curl -i http://localhost:8000/api/v1/resources \
  -H "Authorization: Bearer $TOKEN"
```

## Архитектура

```text
routers/ → services/ → repositories/ → PostgreSQL
               ↓
        ProductionCalendar
```

- `src/routers/` — приём HTTP-запросов, схемы входа и ответа.
- `src/services/` — бизнес-правила, авторизация, границы транзакций.
- `src/repositories/` — запросы SQLAlchemy, которые не делают commit.
- `src/main.py` — lifespan, Swagger по исходному контракту и единая обработка ошибок.
- `src/calendar.py` — асинхронная работа с календарём и кэшем.
- `alembic/` — миграции, в том числе добавленный вручную exclusion constraint PostgreSQL.

## Конкурентность

Чтобы интервалы не пересекались, сервисная проверка дополняется ограничением
`EXCLUDE USING gist` по `resource_id` и полуоткрытому `tstzrange`. Транзакционная
advisory-блокировка делает изменения броней и очередей последовательными,
поэтому лимит 5 и ключи идемпотентности не страдают от гонок. Рядом с бронью
сохраняется снимок изначального ответа. Доступность считается как дополнение
занятых интервалов в пределах UTC-суток.

## Расширение: лист ожидания

`POST /api/v1/waitlist` принимает resource_id, starts_at, ends_at.
Если время занято, можно записаться в очередь; если свободно — ответ
`409 SLOT_NOT_TAKEN`, повторная заявка — `409 WAITLIST_DUPLICATE`.
После отмены (включая автоматическую) первый подходящий участник получает
pending-бронь, которую видит в GET /bookings. Назначение и отмена выполняются атомарно.

## Проверки

```bash
python -m pip install -r requirements.txt
python -m ruff check .
python -m ruff format --check .
python -m pytest tests/unit -v
python -m pytest tests/acceptance -v
python -m pytest tests/acceptance -v
```

Прямая проверка ограничения PostgreSQL и автоматической раздачи слотов:

```bash
docker compose exec -e RUN_DATABASE_TESTS=1 api python -m pytest tests/integration -v
```

Приёмочные тесты рассчитаны на отдельный стенд: фикстура до и после прогона
отменяет активные брони демонстрационных пользователей. Так сохраняется история,
база не пересоздаётся, а лимит проверяется независимо от порядка тестов.
Тесты fail/slow берут отдельные даты, чтобы сработавший кэш не скрывал отказ
календаря. На рабочих данных тесты запускать нельзя.

## Безопасность

`.env` не попадает в Git. Демо-пароли годятся только для локального стенда.
Когда SECRET_KEY не указан, при локальном запуске создаётся временный ключ
процесса; compose же требует явно заданный ключ. В production понадобятся
секреты из хранилища, Argon2id, полноценный провайдер аутентификации
и закрытый доступ к заглушке.
