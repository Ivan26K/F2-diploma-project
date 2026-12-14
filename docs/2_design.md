# РОЗДІЛ 2. ОБҐРУНТУВАННЯ АРХІТЕКТУРНИХ РІШЕНЬ ТА ПРОЄКТУВАННЯ СИСТЕМИ

Вимоги до системи зафіксовано у [srs.md](srs.md); архітектурні рішення — у каталозі [adr/](adr/).

## 2.1 Обґрунтування архітектурного стилю та патернів проєктування

### 2.1.1 Архітектурний стиль

Для системи обрано архітектурний стиль **модульного моноліту** з виділеним процесом фонових задач ([ADR-001](adr/0001-choice-of-technology.md)). Система розгортається як контейнер API Application (FastAPI) та контейнер Background Worker (Celery), що використовують спільну кодову базу доменних модулів `leads`, `distribution`, `deals`, `pipeline`, `users`, `notifications`, `analytics`.

Вибір обумовлено вимогами SRS. Критичний шлях «приймання → дедуплікація → призначення» ([SRS-FUN-02](srs.md#2-functional-requirements), [SRS-FUN-06](srs.md#2-functional-requirements)) виконується в одній ACID-транзакції PostgreSQL без розподілених транзакцій та патерну Saga; це забезпечує гарантію відсутності дублікатів ([SRS-NFR-REL-01](srs.md#3-non-functional-requirements)). Внутрішньопроцесні виклики між модулями усувають мережеву затримку, що спрощує досягнення p95 ≤ 2 с від приймання до призначення ([SRS-NFR-PERF-03](srs.md#3-non-functional-requirements)). Винесення таймерів SLA та сповіщень у воркер ([ADR-002](adr/0002-task-queue-and-broker.md)) дозволяє масштабувати API та фонову обробку незалежно.

Внутрішня організація кожного модуля відповідає принципам **Clean Architecture**: шар Inbound (контролери, middleware, DTO) → шар Core (прикладні та доменні сервіси, сутності) → шар Outbound (репозиторії, адаптери Redis, Telegram, outbox). Залежності спрямовані до ядра; модулі взаємодіють лише через публічні сервісні інтерфейси, що контролюється інструментом import-linter у CI.

### 2.1.2 Патерни проєктування

| Патерн | Компонент | Призначення | Вплив на зв'язність |
|---|---|---|---|
| Repository | `LeadRepository`, `ContactRepository`, `DealRepository` | Ізоляція доступу до PostgreSQL від бізнес-логіки | Ядро залежить від інтерфейсу, а не від SQLAlchemy |
| Unit of Work | `UnitOfWork` (AsyncSession) | Атомарність сценарію приймання та розподілу | Межі транзакції визначає прикладний сервіс |
| Strategy | `AssignmentStrategy`: Weighted, LeastLoaded, RoundRobin | Змінна політика розподілу без зміни `DistributionService` | Нова стратегія додається без модифікації ядра (OCP) |
| Dependency Injection | FastAPI `Depends` | Інжекція репозиторіїв, сховищ, стратегій | Заміна реалізацій у тестах (fakes) |
| Transactional Outbox | `OutboxWriter`, задача `outbox_relay` | Узгодженість БД і черги задач | Модулі обмінюються подіями без прямих викликів |
| Optimistic Locking | Поле `DEALS.version`, `If-Match` | Запобігання lost update | Не потребує утримання блокувань БД |
| Idempotency Key | `IdempotencyStore` | Однократна обробка вебхуків | Ізольовано в Inbound-шарі приймання |

### 2.1.3 Архітектурні рішення

| ADR | Рішення | Статус |
|---|---|---|
| [ADR-001](adr/0001-choice-of-technology.md) | Модульний моноліт з воркером фонових задач | Approved |
| [ADR-002](adr/0002-task-queue-and-broker.md) | Celery з брокером Redis | Approved |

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

## 2.3 Компонентне моделювання та опис серверного ядра (C4 Model: Component)

Для декомпозиції обрано контур **приймання та розподілу лідів** контейнера API Application — він містить критичний шлях системи (SRS-FUN-01…07).

### 2.3.1 Діаграма компонентів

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

### 2.3.2 Опис серверного ядра

**Inbound Layer.** Запит проходить ланцюжок middleware: присвоєння `request_id` і контексту трасування OpenTelemetry → обмеження розміру тіла (64 КБ) → rate limiting (лічильник у Redis, ковзне вікно) → автентифікація (JWT для користувацьких маршрутів, HMAC-SHA256 для вебхуків). Контролер викликає валідацію DTO (Pydantic v2, режим `strict`, заборона невідомих полів) та передає команду у прикладний сервіс. Контролери не звертаються до БД напряму.

**Core Layer.** `LeadIntakeService` реалізує сценарій приймання (алгоритм 1), `DistributionService` — вибір менеджера (алгоритм 2) та перепризначення (алгоритм 3), `DealService` — переходи етапів з перевіркою версії. Доменні інваріанти: лід має не більше одного активного призначення; угода не може перейти з етапу `is_won` або `is_lost` без ролі head; кількість автоматичних перепризначень не перевищує `max_reassign`.

**Outbound Layer.** Репозиторії виконують параметризовані запити SQLAlchemy 2.0 (asyncpg); адаптери `IdempotencyStore` і `DistributedLock` інкапсулюють команди Redis `SET NX EX/PX`; `OutboxWriter` записує події в таблицю `OUTBOX` у поточній транзакції. Задача `outbox_relay` воркера публікує події в черги Celery і позначає їх `published_at`.

### 2.3.3 Алгоритми критичних вузлів

#### 2.3.3.1 Алгоритм 1. Ідемпотентне приймання та дедуплікація ліда

```mermaid
graph TD
    A([Початок]) --> B[/Вхід: Req, Sig, Key, Ts/]
    B --> C{HMAC Req, Secret = Sig AND abs Now - Ts <= 300}
    C -- Ні --> C1[Response := 401] --> Z([Кінець])
    C -- Так --> D{Redis.SETNX idem:Key, processing, EX 86400 = TRUE}
    D -- Ні --> D1[Cached := Redis.GET idem:Key]
    D1 --> D2{Cached = processing}
    D2 -- Так --> D3[Response := 409 Retry-After 1] --> Z
    D2 -- Ні --> D4[Response := Cached] --> Z
    D --> |Так| E[Phone := E164 Req.phone; Email := Lower Req.email]
    E --> F{Phone = NULL AND Email = NULL}
    F -- Так --> F1[Response := 422; Redis.DEL idem:Key] --> Z
    F -- Ні --> G{Lock.acquire contact:Phone, ttl 5 s = TRUE}
    G -- Ні --> G1[Response := 503 Retry-After 1; Redis.DEL idem:Key] --> Z
    G -- Так --> H[Contact := Repo.find Phone OR Email]
    H --> I{Contact = NULL}
    I -- Так --> I1[Contact := Repo.create Phone, Email]
    I -- Ні --> I2[Interaction := Repo.add Contact, Req]
    I1 --> J[Lead := Repo.create Contact, Key]
    I2 --> J2{ActiveLead Contact != NULL}
    J2 -- Так --> J3[Lead := ActiveLead Contact] --> K
    J2 -- Ні --> J
    J --> J4[Assign Lead - Алгоритм 2]
    J4 --> K[UoW.commit; Lock.release]
    K --> L[Redis.SET idem:Key, Lead.id, EX 86400; Response := 202 Lead.id] --> Z
```

#### 2.3.3.2 Алгоритм 2. Зважений розподіл ліда

Вагова функція для менеджера *m*: `Score[m] := w1 · (1 − Active[m] / Max[m]) + w2 · (1 − Recent[m] / MaxRecent) + w3 · ConvRate[m]`, де `Active[m]` — кількість активних лідів, `Recent[m]` — кількість призначень за останню годину, `ConvRate[m]` — конверсія за 30 днів; `w1 + w2 + w3 = 1`.

```mermaid
graph TD
    A([Початок]) --> B[/Вхід: Lead, Strategy, W, Now/]
    B --> C[M := Repo.managers WHERE Shift.starts_at <= Now AND Shift.ends_at > Now AND is_active = TRUE]
    C --> C2[M := M EXCLUDING Lead.previous_assignees]
    C2 --> D{len M = 0}
    D -- Так --> D1[Lead.status := unassigned; Outbox.append EscalateToHead] --> Z([Кінець])
    D -- Ні --> E[Best := NULL; BestScore := -1; i := 0]
    E --> F{i < len M}
    F -- Так --> G{Active M_i < Max M_i}
    G -- Ні --> H[i := i + 1] --> F
    G -- Так --> I[S := Strategy.score M_i, W]
    I --> J{S > BestScore OR S = BestScore AND M_i.last_assigned_at < Best.last_assigned_at}
    J -- Так --> K[Best := M_i; BestScore := S] --> H
    J -- Ні --> H
    F -- Ні --> L{Best = NULL}
    L -- Так --> D1
    L -- Ні --> N[Lead.assigned_user_id := Best.id; Lead.assigned_at := Now; Lead.sla_deadline_at := Now + SLA]
    N --> O[Repo.add LeadAssignment Lead, Best, BestScore]
    O --> P[Outbox.append LeadAssigned, SlaScheduled] --> Z
```

#### 2.3.3.3 Алгоритм 3. Контроль SLA та перепризначення

```mermaid
graph TD
    A([Початок: задача sla_check Lead.id]) --> B[Lead := Repo.get_for_update Lead.id]
    B --> C{Lead = NULL OR Lead.first_contact_at != NULL OR Lead.status IN converted, rejected}
    C -- Так --> Z([Кінець])
    C -- Ні --> D{Now < Lead.sla_deadline_at}
    D -- Так --> D1[Celery.retry eta := Lead.sla_deadline_at] --> Z
    D -- Ні --> E{Lead.reassign_count >= MaxReassign}
    E -- Так --> E1[Lead.status := escalated; Outbox.append EscalateToHead] --> K
    E -- Ні --> F[Lead.reassign_count := Lead.reassign_count + 1]
    F --> G[Assign Lead - Алгоритм 2, reason := sla_breach]
    G --> H[Outbox.append SlaBreached Lead, PreviousManager]
    H --> K[UoW.commit] --> Z
```

Захист від втрати таймера: задача Celery Beat кожні 60 с вибирає ліди `WHERE sla_deadline_at <= Now AND first_contact_at IS NULL AND status = 'assigned'` (частковий індекс) і ставить для них `sla_check`. Блокування рядка `SELECT … FOR UPDATE` усуває гонку між таймером і фіксацією контакту менеджером.

## 2.4 Контур безпеки програмного рішення (Application Security)

Контур безпеки спроєктовано відповідно до OWASP API Security Top 10 (2023) та вимог [SRS-NFR-SEC-01…05](srs.md#3-non-functional-requirements).

| Загроза (OWASP API) | Вектор атаки | Механізм захисту |
|---|---|---|
| API1 Broken Object Level Authorization | Менеджер запитує `/deals/{id}` чужої угоди | Фільтрація за `owner_id` у репозиторії для ролі manager; відповідь 404 замість 403 для приховування існування ресурсу |
| API2 Broken Authentication | Викрадення або перебір токенів | JWT access ≤ 15 хв (EdDSA), refresh-токени з ротацією і детекцією повторного використання (revoke family); argon2id для паролів; блокування після 5 невдалих спроб за 15 хв |
| API3 Broken Object Property Level Authorization | Mass assignment полів `owner_id`, `version` | Окремі DTO для створення та оновлення, `extra="forbid"`; зміна `owner_id` лише для head |
| API4 Unrestricted Resource Consumption | Флуд вебхуків, великі payload | Rate limiting 600/хв на джерело, 100/хв на користувача; ліміт тіла 64 КБ; пагінація з `limit ≤ 100` |
| API5 Broken Function Level Authorization | Виклик `/distribution/settings` менеджером | Декоратор перевірки ролі на рівні маршруту; матриця дозволів у коді та тестах |
| API8 Security Misconfiguration | Відкриті debug-ендпоінти, CORS `*` | Вимкнено `/docs` у production; CORS-allowlist; заголовки HSTS, CSP, X-Content-Type-Options |
| API10 Unsafe Consumption of APIs | Підроблені вебхуки, replay | HMAC-SHA256 над `timestamp.body`, порівняння за сталий час (`hmac.compare_digest`), вікно 300 с, ключ ідемпотентності |
| Injection | SQL-ін'єкції у фільтрах | Лише параметризовані запити SQLAlchemy; allowlist полів сортування |
| Захист персональних даних | Витік телефонів у журналах | Маскування PII у логах; аудит доступу до контактів; Soft Delete з окремою процедурою анонімізації за запитом суб'єкта |

**Керування секретами.** Секрети (ключ підпису JWT, HMAC-секрети джерел, токен Telegram-бота) передаються через змінні оточення з Docker secrets; ротація HMAC-секрету підтримує два активні ключі одночасно.

**Безпека конвеєра.** У CI виконуються Ruff (правила `S` — bandit), pip-audit і Trivy для образів; збірка блокується за наявності вразливостей рівня Critical/High ([SRS-NFR-SEC-04](srs.md#3-non-functional-requirements)).

## 2.5 Специфікація міжсервісних контрактів та топологія API-маршрутів

REST API описано у форматі OpenAPI 3.0: [api/openapi.yaml](api/openapi.yaml). Контракт охоплює ендпоінти приймання вебхуків ([SRS-FUN-01](srs.md#2-functional-requirements), [SRS-FUN-02](srs.md#2-functional-requirements)), автентифікації ([SRS-FUN-04](srs.md#2-functional-requirements)), лідів, угод з оптимістичним блокуванням ([SRS-FUN-09](srs.md#2-functional-requirements)) та аналітики ([SRS-FUN-12](srs.md#2-functional-requirements)).

### 2.5.1 Топологія API-маршрутів

Таблиця 2.1 — Карта інтерфейсних маршрутів системи

| ID | Метод | URI | Вхідні параметри / Payload | Призначення | Контейнер-обробник |
|---|---|---|---|---|---|
| API-REQ-01 | POST | `/api/v1/auth/token` | form: `username`, `password` | Видача JWT | API Application (users) |
| API-REQ-02 | POST | `/api/v1/auth/refresh` | body: `refresh_token` | Ротація токенів | API Application (users) |
| API-REQ-03 | POST | `/api/v1/webhooks/leads/{source}` | headers: `X-Signature`, `X-Timestamp`, `Idempotency-Key`; body: `LeadWebhookPayload` | Приймання ліда | API Application (leads, distribution) |
| API-REQ-04 | GET | `/api/v1/leads` | query: `status`, `assigned_user_id`, `cursor`, `limit` | Список лідів | API Application (leads) |
| API-REQ-05 | GET | `/api/v1/leads/{lead_id}` | path: UUID | Картка ліда | API Application (leads) |
| API-REQ-06 | POST | `/api/v1/leads/{lead_id}/contact-attempts` | body: `type`, `body` | Фіксація першого контакту | API Application (leads) |
| API-REQ-07 | POST | `/api/v1/leads/{lead_id}/reassign` | body: `user_id` (nullable) | Ручне перепризначення | API Application (distribution) |
| API-REQ-08 | GET, PUT | `/api/v1/distribution/settings` | body: `DistributionSettings` | Стратегія, ваги, SLA | API Application (distribution) |
| API-REQ-09 | POST | `/api/v1/deals` | body: `DealCreate` | Створення угоди | API Application (deals) |
| API-REQ-10 | GET, PATCH | `/api/v1/deals/{deal_id}` | header: `If-Match`; body: `DealUpdate` | Перегляд і оновлення угоди | API Application (deals) |
| API-REQ-11 | GET | `/api/v1/analytics/funnel` | query: `pipeline_id`, `from`, `to` | Конверсія воронки | API Application (analytics) + Redis |
| API-REQ-12 | GET | `/api/v1/analytics/managers` | query: `from`, `to` | Ефективність менеджерів | API Application (analytics) + Redis |

### 2.5.2 Потік даних: приймання ліда

1. Рекламна платформа надсилає `POST /api/v1/webhooks/leads/meta` через HTTPS з заголовками `X-Signature`, `X-Timestamp`, `Idempotency-Key`.
2. Nginx завершує TLS, перевіряє ліміт тіла 64 КБ і ліміт частоти для IP джерела, проксіює запит до API Application.
3. Middleware перевіряє HMAC-підпис і часове вікно 300 с; контролер валідує payload (Pydantic).
4. `LeadIntakeService` резервує ключ ідемпотентності в Redis (`SET NX EX 86400`), нормалізує телефон до E.164, отримує розподілене блокування за контактом.
5. У транзакції PostgreSQL створюються або оновлюються записи `CONTACTS`, `LEADS`, `LEAD_ASSIGNMENTS`, `OUTBOX`; транзакція фіксується, блокування знімається.
6. API повертає `202 Accepted` з `lead_id`; відповідь кешується під ключем ідемпотентності.
7. Воркер (`outbox_relay`) публікує події `LeadAssigned` і `SlaScheduled`: задача `notify_telegram` надсилає сповіщення менеджеру, задача `sla_check` планується з `eta = sla_deadline_at`.

### 2.5.3 Потік даних: оновлення угоди з конфліктом версій

1. SPA отримує угоду (`GET /deals/{id}`) з заголовком `ETag: W/"7"`.
2. Менеджер змінює етап; SPA надсилає `PATCH /deals/{id}` з `If-Match: W/"7"`.
3. `DealService` виконує `UPDATE deals SET …, version = version + 1 WHERE id = :id AND version = 7`.
4. Якщо змінено 0 рядків — повертається `409 Conflict` з кодом `deal_version_conflict`; SPA перезавантажує угоду та показує актуальний стан.

## 2.6 Моделювання користувацького досвіду та транзакційних сценаріїв

### 2.6.1 Діаграма прецедентів

![Рисунок 2.7 — Діаграма прецедентів (UML Use Case)](img/use-case.png)

Вихідна модель: [uml/use-case.puml](uml/use-case.puml). Первинні актори: Менеджер, Керівник відділу (успадковує прецеденти Менеджера), Адміністратор, Джерело лідів. Вторинний актор: Telegram Bot API. Прецедент UC-02 ініціюється системним таймером SLA.

### 2.6.2 UC-01. Автоматичне приймання та розподіл ліда

- **Первинний актор:** Джерело лідів (вебформа, рекламна платформа).
- **Вторинні актори:** Telegram Bot API.
- **Короткий опис:** заявка потенційного клієнта автоматично реєструється, дедуплікується і призначається менеджеру з активною зміною; менеджер отримує сповіщення.

**Preconditions:**

- джерело зареєстроване в системі, для нього встановлено HMAC-секрет і статус `active`;
- налаштовано стратегію розподілу та SLA (`sla_seconds > 0`);
- щонайменше один менеджер має активну зміну (`starts_at ≤ now < ends_at`) і `telegram_chat_id ≠ NULL`;
- PostgreSQL і Redis доступні (health check `/health/ready` повертає 200); воркер Celery активний.

**Main Success Scenario:**

| Крок | Дія актора | Реакція та відповідь системи |
|---|---|---|
| 1 | Джерело надсилає `POST /webhooks/leads/{source}` з підписом, часовою міткою та ключем ідемпотентності | Nginx перевіряє ліміт розміру та частоти, проксіює запит |
| 2 | — | Middleware перевіряє HMAC-SHA256 і часове вікно 300 с |
| 3 | — | Redis: `SET idem:{key} processing NX EX 86400` повертає OK |
| 4 | — | Телефон нормалізовано до E.164; отримано блокування `lock:contact:{phone}` |
| 5 | — | Контакт не знайдено; створено `CONTACTS` і `LEADS` (status = new) |
| 6 | — | `DistributionService` обирає менеджера з максимальним `Score`; `LEADS.status := assigned`, встановлено `sla_deadline_at`; створено `LEAD_ASSIGNMENTS` і записи `OUTBOX` |
| 7 | — | Транзакція зафіксована; блокування знято; відповідь `202 {lead_id, duplicate: false}` збережено під ключем ідемпотентності |
| 8 | — | Воркер публікує події: надсилає `sendMessage` у Telegram менеджеру; планує `sla_check` з `eta = sla_deadline_at` |

**Postconditions:** у БД існує один запис `LEADS` зі статусом `assigned` і непорожнім `sla_deadline_at`; створено запис аудиту призначення; у черзі Celery заплановано задачу `sla_check`; менеджер отримав сповіщення; ключ ідемпотентності зберігає `lead_id` 24 год.

**Alternative Flows:**

- **A1 (крок 3) Повторна доставка:** ключ уже існує зі значенням `lead_id` → система повертає збережену відповідь `202` без змін у БД.
- **A2 (крок 5) Контакт існує:** система додає `INTERACTIONS` до наявного контакту; якщо в контакту є активний лід — повертає його `lead_id` з `duplicate: true`, нове призначення не створюється.
- **A3 (крок 6) Немає менеджерів на зміні:** `LEADS.status := unassigned`, подія `EscalateToHead`; керівник отримує сповіщення.
- **A4 (крок 2) Невалідний підпис або прострочена мітка:** відповідь `401`, запис у журналі безпеки, лід не створюється.
- **A5 (крок 4) Немає ні телефону, ні email:** відповідь `422`, ключ ідемпотентності звільняється.

**Exception Flows:**

- **E1 PostgreSQL недоступна:** транзакція відкочується, ключ ідемпотентності видаляється, відповідь `503 Retry-After: 5`; джерело виконує повторну доставку.
- **E2 Redis недоступний:** приймання переходить у деградований режим — ідемпотентність забезпечується лише унікальним індексом `leads.idempotency_key` (порушення унікальності → повернення наявного ліда); подія фіксується метрикою `redis_degraded_total`.
- **E3 Telegram повертає 429/5xx:** задача `notify_telegram` повторюється до 5 разів з експоненційною затримкою; після вичерпання — запис у журналі недоставлених сповіщень. Призначення ліда не скасовується.

### 2.6.3 UC-02. Перепризначення ліда при порушенні SLA

- **Первинний актор:** системний таймер (Celery `sla_check`).
- **Вторинні актори:** Telegram Bot API.
- **Короткий опис:** якщо менеджер не зафіксував контакт до спливу SLA, лід передається іншому менеджеру, а попередній менеджер і керівник отримують сповіщення.

**Preconditions:** лід у статусі `assigned`, `first_contact_at IS NULL`, `now ≥ sla_deadline_at`; `reassign_count < max_reassign`.

**Main Success Scenario:**

| Крок | Дія актора | Реакція та відповідь системи |
|---|---|---|
| 1 | Таймер запускає `sla_check(lead_id)` | Воркер блокує рядок `SELECT … FOR UPDATE` |
| 2 | — | Перевірено: контакт не зафіксовано, термін минув |
| 3 | — | `reassign_count := reassign_count + 1`; алгоритм 2 обирає менеджера, виключаючи попередніх |
| 4 | — | Створено `LEAD_ASSIGNMENTS (reason = sla_breach)`, оновлено `sla_deadline_at`; записано події в `OUTBOX`; транзакція зафіксована |
| 5 | — | Новий менеджер отримує сповіщення про лід; попередній — про порушення SLA |

**Postconditions:** лід призначено новому менеджеру; в історії призначень зафіксовано причину `sla_breach`; заплановано новий `sla_check`; метрика `sla_breaches_total` збільшена.

**Alternative Flows:**

- **A1 (крок 2) Контакт зафіксовано до спрацювання:** задача завершується без змін.
- **A2 (крок 3) `reassign_count ≥ max_reassign`:** `status := escalated`, керівник отримує ескалацію.
- **A3 (крок 3) Немає вільних менеджерів:** `status := unassigned`, ескалація керівнику.

**Exception Flows:**

- **E1 Втрата задачі при перезапуску Redis:** періодична задача Beat (60 с) знаходить прострочені ліди за частковим індексом і повторно ставить `sla_check`.
- **E2 Помилка БД під час транзакції:** відкат, задача повторюється з затримкою (`retry_backoff`), ідемпотентність забезпечується перевіркою стану на кроці 2.

## 2.7 Проєктування та документування моделі даних (ERD)

СУБД: **PostgreSQL 16**. Схема нормалізована до 3NF; первинні ключі — `UUID` (v7, впорядковані за часом для локальності B-Tree індексів); усі таблиці мають `created_at`, `updated_at`; бізнес-сутності — `deleted_at` (Soft Delete).

```mermaid
erDiagram
    USERS ||--o{ SHIFTS : "має"
    USERS ||--o{ LEADS : "призначено"
    USERS ||--o{ DEALS : "відповідальний"
    USERS ||--o{ TASKS : "виконує"
    CONTACTS ||--o{ LEADS : "звертається"
    CONTACTS ||--o{ DEALS : "клієнт"
    COMPANIES |o--o{ CONTACTS : "працює в"
    LEADS ||--o| DEALS : "конвертовано"
    LEADS ||--o{ LEAD_ASSIGNMENTS : "історія призначень"
    USERS ||--o{ LEAD_ASSIGNMENTS : "отримує"
    PIPELINES ||--|{ STAGES : "складається з"
    STAGES ||--o{ DEALS : "містить"
    DEALS ||--o{ DEAL_STAGE_HISTORY : "переходи"
    DEALS ||--o{ INTERACTIONS : "взаємодії"
    DEALS ||--o{ TASKS : "наступні кроки"

    USERS {
        uuid id PK
        varchar(255) email UK
        varchar(255) password_hash
        varchar(16) role "admin | head | manager"
        bigint telegram_chat_id
        smallint max_active_leads
        boolean is_active
        timestamptz created_at
    }
    SHIFTS {
        uuid id PK
        uuid user_id FK
        timestamptz starts_at
        timestamptz ends_at
    }
    COMPANIES {
        uuid id PK
        varchar(255) name
        varchar(32) edrpou
    }
    CONTACTS {
        uuid id PK
        uuid company_id FK
        varchar(255) full_name
        varchar(16) phone_e164 UK "partial unique WHERE deleted_at IS NULL"
        varchar(255) email_normalized
        timestamptz deleted_at
    }
    LEADS {
        uuid id PK
        uuid contact_id FK
        uuid assigned_user_id FK
        varchar(64) source
        varchar(16) status "new | assigned | contacted | converted | rejected | escalated | unassigned"
        varchar(128) idempotency_key UK
        jsonb raw_payload
        timestamptz assigned_at
        timestamptz sla_deadline_at
        timestamptz first_contact_at
        smallint reassign_count
        timestamptz created_at
    }
    LEAD_ASSIGNMENTS {
        uuid id PK
        uuid lead_id FK
        uuid user_id FK
        varchar(16) reason "initial | sla_breach | manual"
        numeric score
        timestamptz created_at
    }
    PIPELINES {
        uuid id PK
        varchar(128) name
    }
    STAGES {
        uuid id PK
        uuid pipeline_id FK
        varchar(128) name
        smallint position
        boolean is_won
        boolean is_lost
    }
    DEALS {
        uuid id PK
        uuid contact_id FK
        uuid lead_id FK
        uuid owner_id FK
        uuid stage_id FK
        numeric amount
        char(3) currency
        integer version "optimistic lock"
        timestamptz created_at
        timestamptz closed_at
        timestamptz deleted_at
    }
    DEAL_STAGE_HISTORY {
        uuid id PK
        uuid deal_id FK
        uuid from_stage_id FK
        uuid to_stage_id FK
        uuid changed_by FK
        timestamptz changed_at
    }
    INTERACTIONS {
        uuid id PK
        uuid deal_id FK
        uuid lead_id FK
        uuid user_id FK
        varchar(16) type "call | email | meeting | note"
        text body
        timestamptz occurred_at
    }
    TASKS {
        uuid id PK
        uuid deal_id FK
        uuid assignee_id FK
        varchar(255) title
        timestamptz due_at
        boolean is_done
    }
    OUTBOX {
        bigint id PK
        varchar(64) event_type
        jsonb payload
        timestamptz created_at
        timestamptz published_at
    }
```

**Індекси та обґрунтування продуктивності.**

| Індекс | Тип | Призначення |
|---|---|---|
| `contacts(phone_e164) WHERE deleted_at IS NULL` | B-Tree, unique partial | Дедуплікація за O(log n), гарантія унікальності на рівні БД |
| `leads(idempotency_key)` | B-Tree, unique | Остання лінія захисту від повторної доставки |
| `leads(assigned_user_id, status)` | B-Tree, composite | Підрахунок активних лідів менеджера для вагової функції |
| `leads(sla_deadline_at) WHERE first_contact_at IS NULL` | B-Tree, partial | Звіряння прострочених SLA задачею Beat |
| `shifts(user_id, starts_at, ends_at)` | B-Tree | Пошук активних змін |
| `deals(stage_id, owner_id)` | B-Tree | Kanban-вибірки та аналітика |
| `outbox(published_at) WHERE published_at IS NULL` | B-Tree, partial | Вибірка неопублікованих подій |
| `leads(raw_payload)` | GIN | Пошук за полями вихідного payload |

Аналітичні агрегати (конверсія, цикл угоди) розраховуються задачами воркера з таблиць `DEAL_STAGE_HISTORY` та `LEAD_ASSIGNMENTS` і кешуються в Redis, тому транзакційні запити не конкурують з аналітичними.

**Схема ключів Redis 7 (Key-Value).** Redis не є джерелом істини: у ньому зберігаються лише тимчасові ключі з TTL, втрата яких не призводить до втрати бізнес-даних. Структуру ключів подано у вигляді classDiagram; пунктирні зв'язки вказують на таблиці PostgreSQL, з якими узгоджено ключі.

```mermaid
classDiagram
    direction LR
    class IdempotencyKey {
        <<String>>
        key idem:IdempotencyKey
        value processing or LeadAccepted JSON
        TTL 86400 s
        SET NX EX
    }
    class ContactLock {
        <<String>>
        key contact:phone_e164
        value owner token uuid
        TTL 5000 ms
        SET NX PX
    }
    class RateLimitCounter {
        <<String>>
        key ratelimit:subject:window
        value INCR counter
        TTL 60 s
    }
    class FunnelCache {
        <<String>>
        key cache:funnel:pipeline_id:from:to
        value FunnelReport JSON
        TTL 60 s
    }
    class ManagersCache {
        <<String>>
        key cache:managers:from:to
        value ManagerStats array JSON
        TTL 60 s
    }
    class CeleryQueue {
        <<List>>
        key celery
        value task message JSON
        TTL none, AOF
    }
    IdempotencyKey ..> LEADS : idempotency_key
    ContactLock ..> CONTACTS : phone_e164
    FunnelCache ..> DEAL_STAGE_HISTORY : aggregate
    ManagersCache ..> LEAD_ASSIGNMENTS : aggregate
    CeleryQueue ..> OUTBOX : events
```

| Ключ | Тип | TTL | Призначення |
|---|---|---|---|
| `idem:{Idempotency-Key}` | String | 86400 с | Ідемпотентність вебхуків (Алгоритм 1) |
| `contact:{phone_e164}` | String | 5000 мс | Розподілене блокування під час дедуплікації |
| `ratelimit:{token \| source}:{window}` | String (counter) | 60 с | Лічильник rate limiting: 100/хв на токен, 600/хв на джерело |
| `cache:funnel:{pipeline_id}:{from}:{to}` | String (JSON) | 60 с | Кеш звіту воронки |
| `cache:managers:{from}:{to}` | String (JSON) | 60 с | Кеш показників менеджерів |
| `celery` | List | — (AOF) | Черга задач Celery ([ADR-002](adr/0002-task-queue-and-broker.md)) |

## 2.8 Інтеграційний аудит та висновок про готовність архітектури

Проведено перехресну перевірку узгодженості артефактів:

| Перевірка | Результат |
|---|---|
| Поля DTO в `openapi.yaml` відповідають атрибутам ERD (`phone_e164`, `version`, `sla_deadline_at`) | Узгоджено |
| Кожен ендпоінт API трасується на вимогу SRS-FUN | Узгоджено |
| Алгоритм 1 забезпечує SRS-NFR-REL-01: подвійний захист (Redis SETNX + унікальний індекс `idempotency_key`) | Узгоджено |
| Алгоритм 3 забезпечує SRS-NFR-REL-02: таймер `eta` + звіряння Beat кожні 60 с | Узгоджено |
| Оптимістичне блокування: поле `DEALS.version`, заголовок `If-Match`, відповідь 409 | Узгоджено |
| Виявлена прогалина: відсутній ендпоінт фіксації першого контакту | Усунено: `POST /leads/{id}/contact-attempts` |
| Виявлена прогалина: відсутнє обмеження розміру `raw_payload` | Усунено: ліміт тіла запиту 64 КБ на рівні Nginx і схеми |

Архітектура, модель даних, контракти та алгоритми узгоджені між собою та з вимогами SRS і є достатніми для переходу до етапу реалізації.

## Висновки до розділу 2

У розділі обґрунтовано архітектурний стиль модульного моноліту з виділеним воркером фонових задач і зафіксовано ключові рішення у форматі ADR. Побудовано модель C4 рівнів Context, Container і Component; кожен контейнер і компонент трасовано на вимоги специфікації SRS. Для критичного контуру приймання та розподілу лідів визначено шари Inbound, Core та Outbound і застосовано патерни Repository, Unit of Work, Strategy, Transactional Outbox, Optimistic Locking та Idempotency Key.

Спроєктовано нормалізовану модель даних PostgreSQL з індексами під критичні запити, REST API-контракт у форматі OpenAPI 3.0 і алгоритми ідемпотентного приймання, зваженого розподілу та контролю SLA. Сформовано контур безпеки відповідно до OWASP API Security Top 10 та специфікації прецедентів з альтернативними та винятковими потоками.

Інтеграційний аудит підтвердив узгодженість архітектури, моделі даних, контрактів і алгоритмів між собою та з нефункціональними вимогами. Програмна реалізація спроєктованих компонентів, їх тестування та експериментальна оцінка стратегій розподілу є предметом Розділу 3.
