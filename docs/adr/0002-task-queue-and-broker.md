# ADR-002: Черга фонових задач — Celery з брокером Redis

- **Статус:** Approved
- **Дата:** 2026-12-05
- **Пов'язані вимоги:** [SRS-FUN-07](../srs.md#2-functional-requirements), [SRS-FUN-11](../srs.md#2-functional-requirements), [SRS-NFR-REL-02](../srs.md#3-non-functional-requirements)

## Context

Потрібне виконання відкладених задач (таймери SLA, нагадування за 15 хв до дедлайну) з точністю ≤ 30 с та повторних спроб доставки сповіщень. Redis уже використовується для кешу та розподілених блокувань.

## Alternatives

1. Celery + Redis (broker) + Celery Beat.
2. Celery + RabbitMQ.
3. ARQ / Taskiq (asyncio-native) + Redis.

## Decision

Обрано **Celery + Redis**: зрілий механізм повторних спроб (`autoretry_for`, `retry_backoff`), відкладені задачі через `eta`/`countdown`, Celery Beat для періодичного звіряння прострочених SLA, інтеграція з OpenTelemetry. Додатковий брокер RabbitMQ не потрібен при цільовому навантаженні.

## Consequences

- **Позитивні:** один інфраструктурний компонент (Redis) для кешу, блокувань і черги; моніторинг через Flower.
- **Негативні:** Redis як брокер не гарантує збереження повідомлень при аварійному перезапуску без AOF — увімкнено `appendonly yes`; задачі SLA додатково звіряються періодичною задачею Beat кожні 60 с (захист від втрати таймера).
