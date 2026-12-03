# Trackademy Backend

> Пет-проект: облегчённая версия бэкенда Trackademy для портфолио.

REST API для EdTech-платформы Trackademy — мультитенантная система для учебных центров: расписание, посещаемость и оценки, задания со сдачей файлов, учебные материалы и геймификация (монеты и магазин наград). Обслуживает мобильный клиент на Kotlin Multiplatform.

**Стек:** Python 3.12 · FastAPI · SQLAlchemy 2.0 (async) + asyncpg · PostgreSQL 16 · Alembic · Redis · MinIO / S3 (boto3) · Pydantic v2 · JWT (PyJWT) + bcrypt · pytest + httpx · Docker Compose · GitHub Actions · ruff

## Возможности

- **Мультитенантность.** Один экземпляр обслуживает много учебных центров: колонка `organization_id` во всех таблицах, организация берётся только из проверенного JWT, репозиторий сам добавляет фильтр по ней к каждому запросу.
- **Роли:** студент, преподаватель, администратор, плюс проверка владения — преподаватель отмечает посещаемость и оценивает работы только в своих группах.
- **Подключение центров:** одноразовые ключи активации (в БД только SHA-256, срок жизни) для первого администратора и invite-код организации для студентов; лимит попыток от перебора.
- **Авторизация:** access JWT + refresh-токены с ротацией и обнаружением повторного использования (украденный токен отзывает всю сессию), rate limit входа в Redis, смена пароля разлогинивает все устройства.
- **Расписание:** правила по дням недели, генерация уроков на период, отмена уроков.
- **Посещаемость и оценки:** массовая отметка с upsert, журнал с фильтрами, статистика по группам с трендом за 30 дней.
- **Задания и сдачи:** черновик → сдача → проверка или возврат на доработку, файлы к заданию и к сдаче.
- **Файлы:** локальный диск или MinIO/S3, тип по сигнатуре (magic bytes) и белый список, потоковый лимит размера, presigned-ссылки, без «осиротевших» файлов при ошибках.
- **Геймификация:** журнал монет (баланс = сумма проводок), монеты за сдачу вовремя — идемпотентно и в одной транзакции со сдачей; магазин наград с остатком и лимитом на студента.
- **Материалы и дашборды** преподавателя и студента.

## Архитектура

```
app/
  main.py              фабрика приложения, lifespan (БД, кеш, хранилище), обработчики ошибок
  api/v1/routers/      тонкие эндпоинты: валидация входа, проверка роли, вызов сервиса
  schemas/             Pydantic-модели запросов и ответов (camelCase в JSON)
  services/            бизнес-логика и правила доступа (access.py)
  repositories/        TenantRepository: запросы к БД, всегда в рамках организации
  models/              SQLAlchemy-модели, 18 таблиц
  core/                конфиг, JWT и пароли, зависимости, ошибки, кеш, типы файлов
  storage/             адаптеры хранилища: local и S3/MinIO за одним протоколом
alembic/               миграции
scripts/               создание учебного центра и ключа активации
tests/                 pytest + httpx.AsyncClient
```

Код разложен по версиям API (`api/v1`), а URL совпадают с теми, что уже использует мобильное приложение (`/api/Auth/login`, `/api/Lesson/by-schedule`, …).

## Запуск

### Docker Compose (API + PostgreSQL + Redis + MinIO)

```bash
docker compose up --build
```

API — http://localhost:8000, Swagger — http://localhost:8000/docs, консоль MinIO — http://localhost:9001. Миграции применяются при старте контейнера.

Создать учебный центр и ключ для первого администратора:

```bash
docker compose exec api python -m scripts.create_organization "Мой центр"
```

### Локально

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # DATABASE_URL, JWT_SECRET, ...
alembic upgrade head
uvicorn app.main:app --reload
```

## Тесты

```bash
pytest                                                                       # SQLite в памяти, ~15 с
TEST_DATABASE_URL=postgresql+asyncpg://trackademy:trackademy@localhost:5432/trackademy pytest   # + тесты гонок
```

- **Изоляция центров:** администратор центра A не может прочитать или изменить данные центра B ни через один из 24 проверенных эндпоинтов.
- **Гонки (только PostgreSQL):** 10 параллельных «Сдать» → одна сдача и одно начисление монет; 10 параллельных покупок при остатке 3 → ровно 3; покупки на сумму больше баланса не проходят.
- **N+1:** тест считает SQL-запросы — их число не зависит от количества уроков на странице.

## CI

Конфигурация GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)): ruff (lint + format) → миграции на чистом PostgreSQL (`upgrade` → `alembic check` → `downgrade` → `upgrade`) → тесты на SQLite и на PostgreSQL → сборка Docker-образа.

## API

| Модуль | Эндпоинты |
|---|---|
| Авторизация | `POST /api/Auth/login`, `/refresh`, `/logout` · `GET /api/Auth/me` · `POST /api/auth/register-admin`, `/join` · `GET /api/Organization` |
| Справочники | `POST /api/Group/get-groups`, `/api/Group` · `PUT /api/Group/{id}/students` · `POST /api/Room/GetAllRooms`, `/api/Room` · `POST /api/Subject/get-subjects`, `/api/Subject` |
| Расписание | `POST /api/Schedule/get-all-schedules`, `/api/Schedule` · `POST /api/Lesson/by-schedule` · `GET /api/Lesson/GetLessonById/{id}` · `POST /api/Lesson/{id}/cancel` |
| Посещаемость | `POST /api/Attendance/mark-bulk`, `/get-all-attendances`, `/stats/groups` · `GET /api/Attendance/stats/groups/{id}/details` |
| Задания | `POST /api/Assignment/create-with-file`, `/get-assignments`, `/my-assignments` · `GET`/`PUT`/`DELETE /api/Assignment/{id}` · `GET /api/Assignment/{id}/download` |
| Сдачи | `POST /api/Submission/assignment/{id}` · `POST /api/Submission/{id}/submit`, `/grade`, `/return` · `GET /api/Submission/{id}` · `GET /api/Submission/file/{id}`, `/file/{id}/url` |
| Материалы | `GET`/`POST /api/Material` · `GET /api/Material/{id}/download`, `/preview` · `DELETE /api/Material/{id}` |
| Дашборды | `GET /api/Dashboard/teacher`, `/api/Dashboard/student` |
| Магазин | `GET /api/MarketItem/organization/{orgId}` · `POST /api/MarketItem` · `GET /api/Coin/{studentId}/organization/{orgId}` · `POST /api/Purchase/organization/{orgId}` · `GET /api/Purchase/student/{studentId}/organization/{orgId}` · `POST /api/Purchase/{id}/complete`, `/cancel` |
| Профиль | `PUT /api/User/update-password` |

Ошибки всегда в одном формате: `{"error": {"code": "not_found", "message": "...", "details": [...]}}`.
