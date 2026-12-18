---
title: "Container Internals & Podman Architecture"
status: not-started
difficulty: advanced
estimated_hours: 38
duration_weeks: 6
prerequisites: [Docker, Docker Compose, Linux basics, systemd, .NET]
tags: [containers, podman, linux, architecture, learning-plan]
---

# Container Internals & Podman Architecture

> [!summary] Цель
> За 6 недель понять Linux container primitives и архитектуру Podman, собрать rootless .NET стенд и защитить архитектурные решения. Расчёт 30–45 часов, ориентир 38 часов.

## Маршрут

| Неделя | Модули | Результат | Часы |
|---|---|---|---:|
| 1 | [[01 — Container Fundamentals]], [[02 — Linux Namespaces]], [[03 — Linux cgroups]] | Процессы, изоляция и limits | 6 |
| 2 | [[04 — OCI Standards]], [[05 — Container Runtimes]], [[06 — Podman Architecture]] | От image manifest до процесса | 6 |
| 3 | [[07 — Rootless Containers]], [[08 — Container Images and Storage]], [[09 — Container Networking]] | Rootless API и сеть | 6 |
| 4 | [[10 — Pods and Kubernetes]], [[11 — Quadlet and systemd]], [[12 — Container Security]] | Автозапуск и security review | 6 |
| 5 | [[13 — Production and CI-CD]], [[14 — Observability and Troubleshooting]], [[15 — Final Project]] | Собрать учебный стенд | 8 |
| 6 | [[15 — Final Project]], [[16 — Interview Questions]], [[17 — Cheat Sheet]], [[18 — Learning Resources]] | Отказ, восстановление, защита | 6 |

## Прогресс

- [ ] [[01 — Container Fundamentals]]
- [ ] [[02 — Linux Namespaces]]
- [ ] [[03 — Linux cgroups]]
- [ ] [[04 — OCI Standards]]
- [ ] [[05 — Container Runtimes]]
- [ ] [[06 — Podman Architecture]]
- [ ] [[07 — Rootless Containers]]
- [ ] [[08 — Container Images and Storage]]
- [ ] [[09 — Container Networking]]
- [ ] [[10 — Pods and Kubernetes]]
- [ ] [[11 — Quadlet and systemd]]
- [ ] [[12 — Container Security]]
- [ ] [[13 — Production and CI-CD]]
- [ ] [[14 — Observability and Troubleshooting]]
- [ ] [[15 — Final Project]]
- [ ] [[16 — Interview Questions]]
- [ ] [[17 — Cheat Sheet]]
- [ ] [[18 — Learning Resources]]

## Связанные материалы

- [[Kubernetes — обучающий гайд]] — scheduling и cluster controllers.
- [[Terraform — обучающий гайд]] — управление инфраструктурой.
- [[Redis — обучающий гайд]] и [[Caching — Dashboard]] — зависимости .NET стенда.
- [[Modern .NET Internals — .NET 11/00 — Dashboard]] — runtime, GC и performance.
- [[Api architecture Patterns]] — связанный материал по архитектуре API.

## Предпосылки

Опыт Docker и .NET, доступ к Debian с systemd user manager. Для упражнений с unshare/runc используй отдельную VM. На домашнем Mac mini сохрани существующие Docker-сервисы и используй отдельные имена, сети и loopback ports.

## Как проходить

После каждого модуля выполни лабораторную, сохрани вывод команд и объясни механизм своими словами. В конце защити выбор rootless, Quadlet или Kubernetes и процедуру восстановления.

## Объём

18 модулей, 82 вопроса с ответами, 14 основных лабораторных, 9 шагов итогового проекта и упражнение по cheat sheet. Файлы стенда находятся в папке `lab`.

