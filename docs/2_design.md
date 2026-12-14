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

## 2.5 Специфікація API-контракту

REST API описано у форматі OpenAPI 3.0: [api/openapi.yaml](api/openapi.yaml). Контракт охоплює ендпоінти приймання вебхуків ([SRS-FUN-01](srs.md#2-functional-requirements), [SRS-FUN-02](srs.md#2-functional-requirements)), автентифікації ([SRS-FUN-04](srs.md#2-functional-requirements)), лідів, угод з оптимістичним блокуванням ([SRS-FUN-09](srs.md#2-functional-requirements)) та аналітики ([SRS-FUN-12](srs.md#2-functional-requirements)).

## 2.6 Алгоритми критичних вузлів

### 2.6.1 Алгоритм 1. Ідемпотентне приймання та дедуплікація ліда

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

### 2.6.2 Алгоритм 2. Зважений розподіл ліда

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

### 2.6.3 Алгоритм 3. Контроль SLA та перепризначення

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
