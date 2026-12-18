---
title: "09 — Container Networking"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 09 — Container Networking

## Цель

Разобрать путь пакета.

## Проблема и теория

Network namespace имеет интерфейсы и routes. Rootful bridge соединяет контейнеры через virtual interfaces, NAT и port forwarding. Netavark настраивает сеть, Aardvark DNS обслуживает имена контейнеров в поддерживаемых сетях. Rootless networking часто использует pasta или slirp4netns.

## Внутреннее устройство

Публикация порта связывает host address с container port. Внутри контейнера localhost указывает на его namespace. В pod containers обычно разделяют network namespace. nftables/iptables и rootless forwarding различаются по конфигурации.

```mermaid
flowchart LR
  Client --> Port[Published host port]
  Port --> Forward[Network forwarding]
  Forward --> API[API namespace]
  API --> DNS[Container DNS]
  DNS --> Redis[Redis namespace]
```

## Практическая лабораторная

Создай отдельную сеть и проверь DNS между контейнерами. Подключи к ней тестовые PostgreSQL и Redis, затем API. Ограничь публикацию порта loopback.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
podman network create course-net
podman run -d --name course-redis --network course-net docker.io/library/redis:alpine
podman run --rm --network course-net docker.io/library/alpine:latest nslookup course-redis
podman network inspect course-net
podman rm -f course-redis
podman network rm course-net
```

## Production и безопасность

Не публикуй базу и Redis на 0.0.0.0 без необходимости. Host networking уменьшает изоляцию и меняет поведение портов.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Почему API не видит Redis по localhost? Где проверять DNS и routing?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://docs.podman.io/en/stable/markdown/podman-network.1.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Диагностика пути пакета

Проверь `podman network inspect course-net`, затем DNS из контейнера и слушающий порт приложения. Для rootful bridge изучи `ip link`, `ip route` и правила nftables с нужными правами. Rootless pasta может не создавать видимый host bridge.

Если API обращается к Redis по localhost, запрос идёт в собственный namespace. Используй имя контейнера в общей сети. Для доступа с хоста публикуй только порт API на loopback и проверяй firewall.

[[00 — Dashboard]]

