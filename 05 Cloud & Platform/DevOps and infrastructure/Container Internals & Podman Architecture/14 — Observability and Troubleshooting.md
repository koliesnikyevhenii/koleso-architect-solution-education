---
title: "14 — Observability and Troubleshooting"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 14 — Observability and Troubleshooting

## Цель

Диагностировать контейнер по слоям.

## Проблема и теория

Начинай с lifecycle и exit code, затем проверяй logs, resource limits, storage, DNS и routes. podman inspect показывает конфигурацию, stats — ресурсы, events — события. journald связывает события systemd с сервисом.

## Внутреннее устройство

OpenTelemetry SDK приложения создаёт traces и metrics, Collector принимает и экспортирует их. Prometheus собирает metrics, Grafana отображает. Контейнерные метрики требуют отдельного сборщика. strace и tcpdump требуют прав и могут содержать чувствительные данные.

## Практическая лабораторная

Сломай только учебный контейнер неверным port или env. Найди причину через inspect, logs и events. Добавь .NET traces и проверь путь HTTP → API → PostgreSQL/Redis.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
podman ps -a
podman inspect course-web
podman logs course-web
podman stats --no-stream
podman events --since 10m --stream=false
ss -lnt
```

## Production и безопасность

Не собирай payloads, токены и connection strings в telemetry. Ограничивай доступ к dashboard и retention.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Как отличить OOM от crash? Как диагностировать недоступный порт?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://opentelemetry.io/docs/)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Диагностика по сигналам

При ошибке 503 проверь Caddy, API readiness, DB/Redis connectivity и trace request. При росте p99 сравни CPU throttling, memory pressure и downstream latency. При падении контейнера сопоставь journal, exit status и cgroup memory.events.

Собери traces приложения через OpenTelemetry Collector, а metrics через Prometheus. Настрой alert на sustained errors и saturation. Для tcpdump и strace используй учебное окружение и ограничивай сбор чувствительных данных.

[[00 — Dashboard]]

