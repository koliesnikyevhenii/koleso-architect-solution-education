---
title: "02 — Linux Namespaces"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 02 — Linux Namespaces

## Цель

Разобрать изоляцию Linux.

## Проблема и теория

PID namespace меняет видимость PID, network даёт отдельный сетевой стек, mount — таблицу mounts, UTS — hostname, IPC — IPC objects. User namespace отображает UID/GID, cgroup namespace меняет видимость иерархии, time namespace — offsets некоторых часов.

## Внутреннее устройство

clone создаёт процесс с namespaces, unshare отделяет текущий процесс от выбранных namespaces, setns присоединяет процесс к существующему. /proc отражает namespace контекста монтирования, /sys предоставляет интерфейсы ядра. Изоляция требует корректных mounts и прав.

```mermaid
flowchart TB
  Kernel[Linux kernel] --> PID[PID namespace]
  Kernel --> Net[Network namespace]
  Kernel --> Mount[Mount namespace]
  Kernel --> User[User namespace]
```

## Практическая лабораторная

В отдельной Debian VM или тестовом хосте создай минимальный процесс и сравни его namespaces. Команда требует root и поддержки user namespaces.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
sudo unshare --mount --uts --pid --fork --mount-proc bash
hostname
ps aux
exit
lsns
```

## Production и безопасность

unshare с sudo даёт привилегированный процесс. Не меняй mounts хоста без отдельного mount namespace. setns требует соответствующих прав.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Чем PID namespace отличается от cgroup? Почему /proc может показывать неожиданные PID?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://man7.org/linux/man-pages/man7/namespaces.7.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Проверка отдельных namespaces

Посмотри ссылки `/proc/self/ns`. Идентификаторы одинаковых namespaces совпадают. Для сравнения запусти контейнер и получи host PID через `podman inspect --format '{{.State.Pid}}' NAME`. Затем посмотри `ls -l /proc/PID/ns` при наличии прав.

Для сетевой диагностики используй `nsenter --target PID --net ip addr` с соответствующими правами. User namespace и mount namespace имеют собственные правила доступа. Не используй nsenter для изменения сети рабочего сервера.

[[00 — Dashboard]]

