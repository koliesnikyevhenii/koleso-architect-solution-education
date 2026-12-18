---
title: "07 — Rootless Containers"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 07 — Rootless Containers

## Цель

Понять UID mapping и ограничения.

## Проблема и теория

User namespace отображает UID 0 внутри на обычный UID хоста и subordinate UID/GID из /etc/subuid и /etc/subgid. Права root внутри ограничены namespace. Rootless storage и network требуют дополнительных механизмов, например fuse-overlayfs и pasta или slirp4netns.

## Внутреннее устройство

UID mapping влияет на bind mounts. podman unshare показывает mapping в user namespace. Rootless ограничен портами и возможностями ядра, делегированием cgroups и настройками сети. Rootful контейнеры используют другой storage и набор контейнеров.

```mermaid
flowchart LR
  Inside[UID 0 in user namespace] --> Map[UID mapping]
  Map --> Host[Unprivileged host UID]
```

## Практическая лабораторная

Запусти контейнер без sudo, сравни id и uid_map. Создай отдельный каталог и проверь доступ из контейнера с подходящим UID. Не меняй права системных каталогов.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
id
cat /etc/subuid
cat /etc/subgid
podman unshare cat /proc/self/uid_map
podman run --rm docker.io/library/alpine:latest id
```

## Production и безопасность

Опция :U рекурсивно меняет ownership на хосте. Используй только отдельный учебный каталог. Не ослабляй права через chmod 777.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Почему root внутри не root снаружи? Когда пригодится :U для volume и что он меняет?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://docs.podman.io/en/stable/markdown/podman-unshare.1.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### UID mapping на примере

Если UID 0 внутри отображён на UID 1000 снаружи, процесс root внутри действует как обычный пользователь хоста. Остальные UID могут отображаться на выделенный диапазон subordinate IDs. Точная карта выводится в `uid_map` и `gid_map`.

Для bind mount создай каталог в домашней папке и проверь чтение и запись от UID приложения. Rootless Docker использует сходные kernel primitives, но управление daemon и сетью отличается. Укажи, какие права потребовались для каждого варианта.

[[00 — Dashboard]]

