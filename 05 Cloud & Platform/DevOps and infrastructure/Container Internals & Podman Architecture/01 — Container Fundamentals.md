---
title: "01 — Container Fundamentals"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 01 — Container Fundamentals

## Цель

Понять контейнер как процесс Linux.

## Проблема и теория

Виртуальная машина запускает собственное ядро, контейнер использует ядро хоста. Namespaces меняют видимость ресурсов, cgroups учитывают и ограничивают потребление. Образ даёт файловую систему и параметры запуска, процесс создаёт runtime.

## Внутреннее устройство

Docker появился как удобный интерфейс сборки и запуска поверх Linux primitives. Podman использует libpod и OCI runtime без обязательного центрального daemon. Docker CLI обычно обращается к dockerd, который взаимодействует с containerd. Оба подхода запускают обычные процессы ядра.

```mermaid
flowchart LR
  CLI[CLI] --> Engine[Engine or libpod]
  Engine --> Runtime[OCI runtime]
  Runtime --> Process[Linux process]
  Process --> Kernel[Linux kernel]
```

## Практическая лабораторная

На Debian сравни процесс на хосте и внутри контейнера. Найди PID контейнера и проверь /proc.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
podman run -d --name course-web docker.io/library/nginx:stable
podman inspect course-web
podman top course-web
podman rm -f course-web
```

## Production и безопасность

Daemonless не исключает фоновые процессы, например conmon или API service. Не считай контейнер границей безопасности уровня VM.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Что происходит после podman run? Почему контейнер делит ядро с хостом?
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

### История и границы

LXC предоставил удобный интерфейс к Linux containers до появления Docker. Docker сделал распространение образов и workflow сборки массовыми. Podman использует OCI ecosystem и ориентируется на daemonless CLI и rootless execution. Важная граница проходит между image, конфигурацией запуска и уже работающим процессом.

Сравни два сценария отказа. При остановке CLI контейнер продолжает работать, если запуск был detached. При отказе управляющего компонента проверь конкретную реализацию и restart policy. Запиши, кто отвечает за восстановление после reboot.

[[00 — Dashboard]]

