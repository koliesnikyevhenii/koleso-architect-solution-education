---
title: "06 — Podman Architecture"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 06 — Podman Architecture

## Цель

Понять libpod и модель управления.

## Проблема и теория

Podman CLI вызывает libpod, которая управляет containers, pods, images и networks. OCI runtime создаёт процесс, conmon отслеживает его lifecycle и вывод. API service опционален и может активироваться через systemd socket.

## Внутреннее устройство

Podman не требует постоянно работающего центрального daemon для CLI. Podman Machine предоставляет Linux VM на системах без Linux kernel. Buildah собирает образы, Skopeo копирует и инспектирует их. Compose provider запускается отдельно через podman compose, возможности зависят от provider.

```mermaid
flowchart LR
  CLI[Podman CLI] --> Lib[libpod]
  Lib --> OCI[OCI runtime]
  Lib --> Conmon[conmon]
  OCI --> Process[Container process]
```

## Практическая лабораторная

Установи Podman из Debian repository, проверь версию и запусти rootless API socket только для своего пользователя. Собери .NET image из Dockerfile и проверь Compose в отдельной папке.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
sudo apt-get update
sudo apt-get install podman
podman version
podman info --debug
systemctl --user enable --now podman.socket
podman compose version
```

## Production и безопасность

Compose provider может потребовать отдельной установки. Docker API compatibility ограничена реализованными endpoints. Socket даёт широкие права на контейнеры пользователя.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Почему API socket может отсутствовать при работающем CLI? Что делает libpod?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://docs.podman.io/en/stable/Introduction.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### От CLI до API

Podman CLI работает с локальным storage и libpod. REST API позволяет удалённым клиентам использовать service через socket, который может активироваться systemd. Для rootless socket обычно находится в runtime directory пользователя. Podman Desktop управляет локальными и удалёнными environments, а Podman Machine запускает Linux VM там, где требуется Linux kernel.

Сравни `podman info --debug` с `docker info`. Отметь storage driver, cgroup manager, network backend и rootless status. Совместимость Compose проверь на volumes, healthchecks, networks и build context.

[[00 — Dashboard]]

