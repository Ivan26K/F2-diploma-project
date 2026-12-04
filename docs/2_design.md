# РОЗДІЛ 2. ОБҐРУНТУВАННЯ АРХІТЕКТУРНИХ РІШЕНЬ ТА ПРОЄКТУВАННЯ СИСТЕМИ

Вимоги до системи зафіксовано у [srs.md](srs.md); архітектурні рішення — у каталозі [adr/](adr/).

## 2.2 Контекстне та контейнерне моделювання системи (C4 Model)

### 2.2.1 Рівень 1. System Context

```mermaid
C4Context
    title System Context — CRM Lead Distribution Platform
    Person(manager, "Менеджер", "Обробляє ліди та угоди")
    Person(head, "Керівник відділу", "Налаштовує воронку, SLA, переглядає аналітику")
    Person(admin, "Адміністратор", "Керує користувачами та інтеграціями")
    System(crm, "CRM Platform", "Приймання, розподіл лідів, контроль SLA, воронка, аналітика")
    System_Ext(sources, "Джерела лідів", "Вебформи, рекламні платформи")
    System_Ext(telegram, "Telegram Bot API", "Доставка сповіщень")
    System_Ext(monitoring, "Prometheus / Grafana", "Збирання метрик")
    Rel(manager, crm, "Працює з лідами", "HTTPS")
    Rel(head, crm, "Налаштування та аналітика", "HTTPS")
    Rel(admin, crm, "Адміністрування", "HTTPS")
    Rel(sources, crm, "Вебхуки заявок", "REST / HTTPS, HMAC-SHA256")
    Rel(crm, telegram, "Сповіщення", "REST / HTTPS")
    Rel(monitoring, crm, "Scrape метрик", "HTTP /metrics")
```

**Опис.** Система взаємодіє з трьома ролями користувачів через вебінтерфейс та з трьома зовнішніми системами. Вхідні заявки автентифікуються HMAC-підписом ([SRS-FUN-01](srs.md#2-functional-requirements)); вихідні сповіщення надсилаються через Telegram Bot API ([SRS-FUN-11](srs.md#2-functional-requirements)).

### 2.2.2 Рівень 2. Container Diagram

```mermaid
C4Container
    title Container Diagram — CRM Lead Distribution Platform
    Person(user, "Користувач", "Менеджер / Керівник / Адміністратор")
    System_Ext(sources, "Джерела лідів", "Вебформи, рекламні платформи")
    System_Ext(telegram, "Telegram Bot API")
    Container_Boundary(crm, "CRM Platform") {
        Container(proxy, "Reverse Proxy", "Nginx", "TLS termination, rate limiting, статика SPA")
        Container(spa, "Web SPA", "Vue.js 3, TypeScript", "Kanban воронки, дашборди")
        Container(api, "API Application", "Python 3.12, FastAPI", "Модульний моноліт: leads, distribution, deals, pipeline, users, analytics")
        Container(worker, "Background Worker", "Celery", "Таймери SLA, сповіщення, перерахунок аналітики, outbox relay")
        Container(beat, "Scheduler", "Celery Beat", "Періодичне звіряння SLA, очищення ключів")
        ContainerDb(db, "Relational DB", "PostgreSQL 16", "Контакти, ліди, угоди, outbox, аудит")
        ContainerDb(redis, "Cache & Broker", "Redis 7", "Кеш аналітики, idempotency keys, locks, черга Celery")
    }
    Rel(user, proxy, "Використовує", "HTTPS")
    Rel(proxy, spa, "Віддає статику", "HTTP")
    Rel(spa, proxy, "API-запити", "REST / HTTPS, JSON, JWT")
    Rel(proxy, api, "Проксіює", "HTTP/1.1")
    Rel(sources, proxy, "Вебхуки", "REST / HTTPS, HMAC")
    Rel(api, db, "Читання / запис", "SQL / TCP, asyncpg")
    Rel(api, redis, "Кеш, locks, idempotency", "RESP / TCP")
    Rel(api, redis, "Публікація задач", "Celery protocol / RESP")
    Rel(worker, redis, "Споживання задач", "Celery protocol / RESP")
    Rel(worker, db, "Читання / запис", "SQL / TCP")
    Rel(beat, redis, "Планування задач", "RESP / TCP")
    Rel(worker, telegram, "sendMessage", "REST / HTTPS")
```

**Опис контейнерів.**

| Контейнер | Технологія | Відповідальність | Трасування |
|---|---|---|---|
| Reverse Proxy | Nginx | TLS, rate limiting на рівні джерела, роздача SPA | [SRS-NFR-SEC-03](srs.md#3-non-functional-requirements) |
| Web SPA | Vue.js 3, TS | Інтерфейс воронки, задач, аналітики | [SRS-FUN-08](srs.md#2-functional-requirements), [SRS-FUN-12](srs.md#2-functional-requirements) |
| API Application | FastAPI | Бізнес-логіка всіх модулів; базується на [ADR-001](adr/0001-choice-of-technology.md) | SRS-FUN-01…10, 12, 13 |
| Background Worker | Celery | Асинхронні задачі; базується на [ADR-002](adr/0002-task-queue-and-broker.md) | [SRS-FUN-07](srs.md#2-functional-requirements), [SRS-FUN-11](srs.md#2-functional-requirements) |
| Scheduler | Celery Beat | Періодичне звіряння прострочених SLA | [SRS-NFR-REL-02](srs.md#3-non-functional-requirements) |
| Relational DB | PostgreSQL 16 | Транзакційні дані, outbox, аудит | [SRS-FUN-13](srs.md#2-functional-requirements) |
| Cache & Broker | Redis 7 (AOF) | Кеш, ключі ідемпотентності, блокування, черга | [SRS-FUN-02](srs.md#2-functional-requirements), [SRS-NFR-PERF-04](srs.md#3-non-functional-requirements) |

## 2.3 Компонентне моделювання критичного сервісу (C4 Model: Component)

Для декомпозиції обрано контур **приймання та розподілу лідів** контейнера API Application — він містить критичний шлях системи (SRS-FUN-01…07).

```mermaid
C4Component
    title Component Diagram — API Application: lead intake & distribution
    Container_Ext(proxy, "Reverse Proxy", "Nginx")
    ContainerDb_Ext(db, "PostgreSQL")
    ContainerDb_Ext(redis, "Redis")
    Container_Boundary(api, "API Application") {
        Component(mw, "Security Middlewares", "FastAPI middleware", "HMAC verification, JWT auth, rate limit, request id")
        Component(webhookCtl, "WebhookController", "FastAPI router", "POST /webhooks/leads/{source}")
        Component(leadCtl, "LeadController", "FastAPI router", "CRUD лідів, фіксація контакту")
        Component(schemas, "DTO Validators", "Pydantic v2", "Валідація та нормалізація вхідних даних")
        Component(intake, "LeadIntakeService", "Application service", "Ідемпотентність, дедуплікація, створення ліда")
        Component(dist, "DistributionService", "Domain service", "Вибір менеджера, перепризначення")
        Component(strategy, "AssignmentStrategy", "Strategy pattern", "Weighted / LeastLoaded / RoundRobin")
        Component(uow, "UnitOfWork", "SQLAlchemy AsyncSession", "Межі транзакції")
        Component(repos, "Repositories", "SQLAlchemy 2.0", "Lead, Contact, Manager, Shift, Outbox")
        Component(idem, "IdempotencyStore", "redis-py", "SET NX ключів, кеш відповіді")
        Component(lock, "DistributedLock", "redis-py", "Блокування за нормалізованим контактом")
        Component(outbox, "OutboxWriter", "Transactional Outbox", "Події LeadAssigned, SlaScheduled")
    }
    Rel(proxy, mw, "HTTP-запит", "HTTP/1.1")
    Rel(mw, webhookCtl, "Передає перевірений запит", "ASGI call")
    Rel(mw, leadCtl, "Передає автентифікований запит", "ASGI call")
    Rel(webhookCtl, schemas, "Валідує payload", "Pydantic")
    Rel(webhookCtl, intake, "ingest(cmd)", "DI / interface call")
    Rel(leadCtl, dist, "register_contact()", "DI / interface call")
    Rel(intake, idem, "check_and_reserve(key)", "interface call")
    Rel(intake, lock, "acquire(contact_key)", "interface call")
    Rel(intake, dist, "assign(lead)", "interface call")
    Rel(dist, strategy, "select(candidates)", "Strategy")
    Rel(intake, uow, "commit()", "Unit of Work")
    Rel(dist, repos, "load candidates", "Repository")
    Rel(uow, repos, "надає сесію", "DI")
    Rel(dist, outbox, "append(event)", "interface call")
    Rel(repos, db, "SQL", "asyncpg / TCP")
    Rel(idem, redis, "SET NX EX", "RESP")
    Rel(lock, redis, "SET NX PX", "RESP")
```

**Опис шарів.**

- **Inbound (Middlewares, Controllers, DTO):** перевірка HMAC-підпису та часової мітки вебхука, автентифікація JWT, rate limiting, валідація Pydantic. Контролери не містять бізнес-логіки.
- **Core (Application/Domain Services, Strategy):** `LeadIntakeService` реалізує сценарій приймання; `DistributionService` інкапсулює правила вибору менеджера; стратегії підключаються через інтерфейс `AssignmentStrategy` (принцип Open/Closed).
- **Outbound (Repositories, Redis-адаптери, Outbox):** доступ до даних через репозиторії та `UnitOfWork`; події записуються в таблицю outbox у тій самій транзакції та публікуються воркером.

Залежності спрямовані до ядра (Dependency Inversion): сервіси ядра залежать від абстракцій репозиторіїв і сховищ, реалізації інжектуються через FastAPI `Depends`.

## 2.4 Архітектурні рішення

| ADR | Рішення | Статус |
|---|---|---|
| [ADR-001](adr/0001-choice-of-technology.md) | Модульний моноліт з воркером фонових задач | Approved |
| [ADR-002](adr/0002-task-queue-and-broker.md) | Celery з брокером Redis | Approved |
