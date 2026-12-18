---
title: "03 — Linux cgroups"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 03 — Linux cgroups

## Цель

Понять учёт и ограничения ресурсов.

## Проблема и теория

cgroups группируют процессы и распределяют ресурсы. В v2 единая иерархия, контроллеры cpu, memory, io и pids. CPU quota ограничивает время CPU, memory.max ограничивает память группы, при давлении возможен OOM kill.

## Внутреннее устройство

CPU throttling увеличивает latency даже при наличии свободного CPU на хосте. .NET учитывает доступные CPU и memory limits в поддерживаемых средах, но GC heap, native memory и buffers делят общий лимит. ThreadPool реагирует на блокировки и нагрузку, поэтому измеряй поведение.

## Практическая лабораторная

Посмотри режим cgroups и запусти ограниченный контейнер с тестовым .NET API. Сравни stats и GC metrics при разных лимитах.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
stat -fc %T /sys/fs/cgroup
cat /sys/fs/cgroup/cgroup.controllers
podman run --rm --memory 256m --cpus 1 docker.io/library/alpine:latest cat /proc/self/cgroup
```

## Production и безопасность

В rootless режиме ограничения зависят от cgroups v2, systemd и делегирования. Не предполагай, что опция применена без проверки.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Почему OOMKilled возможен при свободной памяти хоста? Как CPU quota влияет на P99?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://docs.kernel.org/admin-guide/cgroup-v2.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Измерение .NET под ограничениями

Проверь `memory.current`, `memory.max`, `memory.events` и `cpu.stat` в cgroup контейнера. Путь может отличаться в зависимости от namespace и systemd delegation. Сравни CPU throttling с p95 latency API и GC pause time. Для диагностики .NET используй dotnet-counters в доступном диагностическом окружении.

Установи два разных memory limits и повтори одинаковую нагрузку. Запиши peak RSS, GC heap и число OOM. Heap hard limit настраивается отдельно от общего memory limit, поэтому оставь запас для native allocations.

[[00 — Dashboard]]

