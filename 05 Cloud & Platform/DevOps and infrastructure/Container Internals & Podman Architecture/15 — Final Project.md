---
title: "Production-ready .NET Infrastructure with Rootless Podman"
status: not-started
difficulty: advanced
estimated_hours: 6
---

# 15 — Final Project

## Цель

Разверни учебную инфраструктуру на Debian с rootless Podman и Quadlet. API обращается к PostgreSQL и Redis, Caddy проксирует HTTP, OpenTelemetry Collector принимает telemetry, Prometheus собирает metrics, Grafana показывает их. Это учебная основа для production review. Для реального production отдельно нужны TLS, доступы, backup, HA и управление секретами.

```mermaid
flowchart TB
  Client --> Caddy
  Caddy --> API[ASP.NET Core]
  API --> PG[(PostgreSQL)]
  API --> Redis[(Redis)]
  API --> OTel[OpenTelemetry Collector]
  Prom[Prometheus] --> OTel
  Grafana --> Prom
```

## Файлы

В папке `lab` находятся API, Containerfile, конфигурации и Quadlet units. Образы и версии зафиксируй в своём deployment manifest после проверки в registry. Пример рассчитан на Debian с systemd user manager и Podman с поддержкой Quadlet.

## Порядок выполнения

1. Проверь `podman version`, `podman info --debug`, `systemctl --user status` и доступность свободного порта 18080. На старом Debian package Quadlet может отсутствовать.
2. Скопируй `lab` в отдельный каталог `~/container-course`. Собери API командой `podman build -t localhost/course-api:dev -f Containerfile .` из этого каталога.
3. Создай два secret через `podman secret create course-db-password -` и `podman secret create course-grafana-password -`. Введи отдельные учебные пароли через stdin. Не записывай пароли в shell history.
4. Скопируй файлы из `quadlet` в `~/.config/containers/systemd/`. Пути в units ожидают каталог `~/container-course`.
5. Выполни `systemctl --user daemon-reload`. Запусти `systemctl --user start course-api.service course-caddy.service course-grafana.service`. Зависимости подтянут сеть, volumes, DB, Redis и telemetry.
6. Открой `http://127.0.0.1:18080/health`. При удалённом сервере используй SSH port forwarding. Grafana доступна на loopback 13000 с паролем из secret.
7. Проверь `podman ps`, `journalctl --user -u course-api.service` и Prometheus targets. Grafana data source загружается из provisioning файла и обращается к `http://course-prometheus:9090` внутри сети.
8. Проверь остановку API и restart policy, сохранность PostgreSQL volume после перезапуска и восстановление dump в отдельную БД.
9. Настрой pipeline с build, scan, SBOM, sign и deploy закреплённого digest. Сохрани предыдущий digest для rollback.

## Критерии готовности

- [ ] Все контейнеры запускаются без root и доступны только в нужной сети.
- [ ] API отвечает и проверяет PostgreSQL/Redis.
- [ ] Telemetry видна в Collector и Prometheus.
- [ ] Перезапуск user service сохраняет данные PostgreSQL.
- [ ] Сделан backup и восстановление в отдельную БД.
- [ ] Образ просканирован, SBOM и подпись проверены.
- [ ] Записаны ограничения, SLO и процедура rollback.

## Восстановление

При отказе API изучи journal и exit code. При потере DB проверь volume и backup, не удаляй volume при диагностике. Для rollback останови API, верни предыдущий digest в unit и выполни daemon-reload и restart. Миграции схемы требуют совместимости с предыдущей версией приложения.

> [!note] Ограничения
> Конфигурации предназначены для учебного стенда. Проверка на твоём Debian ещё не выполнена. Версии Podman, Quadlet, образов и доступность registry могут отличаться. Развёртывай рядом с существующим Docker с отдельными именами, сетью и портами.

[[11 — Quadlet and systemd]] · [[12 — Container Security]] · [[14 — Observability and Troubleshooting]]

