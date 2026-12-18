---
title: "08 — Container Images and Storage"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 08 — Container Images and Storage

## Цель

Изучить layers и copy-on-write.

## Проблема и теория

OCI layers содержат изменения файловой системы. OverlayFS объединяет lower layers и writable upper layer, при первой записи возможен copy-up. Bind mount показывает путь хоста, named volume управляется container engine и живёт отдельно от контейнера.

## Внутреннее устройство

Multi-stage build отделяет SDK от runtime. Chiseled и distroless образы уменьшают набор компонентов, но требуют другого подхода к диагностике. Build cache зависит от входов инструкции и контекста. Storage driver выбирается по возможностям хоста.

## Практическая лабораторная

Собери ASP.NET Core API в multi-stage image. Сравни размер с SDK image, inspect layers и сохранность файла в named volume после удаления контейнера.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
podman image inspect docker.io/library/alpine:latest
podman volume create course-data
podman run --rm -v course-data:/data docker.io/library/alpine:latest sh -c 'echo hello > /data/example'
podman run --rm -v course-data:/data docker.io/library/alpine:latest cat /data/example
```

## Production и безопасность

Не редактируй overlay storage вручную. Данные PostgreSQL требуют backup и подходящего постоянного тома.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Что происходит при записи в lower layer? Чем volume отличается от writable layer?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://docs.podman.io/en/stable/markdown/podman-volume.1.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Слои .NET образа

Размести COPY проекта и restore перед COPY исходников, чтобы изменение C# не сбрасывало слой восстановления пакетов. Multi-stage build исключает SDK из финального image. Проверь архитектуру через `podman image inspect` и сравни `podman history` для build и runtime images.

Chiseled images могут не содержать shell и package manager. Для diagnostics используй внешние средства и отдельный debug image. Проверяй ICU и timezone dependencies при выборе минимального .NET image.

[[00 — Dashboard]]

