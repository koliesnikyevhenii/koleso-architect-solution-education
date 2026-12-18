---
title: "04 — OCI Standards"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 04 — OCI Standards

## Цель

Связать image, distribution и runtime specs.

## Проблема и теория

OCI Image Spec описывает manifest, config и layers. Distribution Spec задаёт обмен blobs и manifests через registry API. Runtime Spec описывает bundle с rootfs и config.json для запуска процесса.

## Внутреннее устройство

Manifest связывает config и слои через digests. Image index может ссылаться на manifests разных архитектур. Tag изменяем, digest адресует содержимое. Runtime bundle создаётся из образа отдельным инструментом, runc запускает bundle и не скачивает images.

## Практическая лабораторная

Посмотри raw manifest через Skopeo, затем распакуй учебный образ через umoci и запусти отдельный bundle через runc в изолированной VM с нужными правами. Сравни config.json и image config.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
skopeo inspect --raw docker://docker.io/library/alpine:latest
skopeo inspect docker://docker.io/library/alpine:latest
# В отдельной VM при наличии umoci и runc:
# skopeo copy docker://docker.io/library/alpine:latest oci:alpine-oci:demo
# umoci unpack --image alpine-oci:demo bundle
```

## Production и безопасность

Проверяй digest и происхождение образа. Не запускай незнакомые bundles с привилегиями на рабочем хосте.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Почему tag не гарантирует воспроизводимость? Чем image config отличается от runtime config?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://github.com/opencontainers)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Из image в runtime bundle

Registry отдаёт manifest и blobs по digest. Распаковка слоёв создаёт rootfs, а runtime config задаёт process, mounts, namespaces и resources. `runc` принимает bundle локально. В отдельной disposable VM при наличии umoci и runc выполни следующие команды.

```bash
skopeo copy docker://docker.io/library/alpine:latest oci:alpine-oci:demo
umoci unpack --image alpine-oci:demo bundle
cat bundle/config.json
sudo runc run --bundle bundle course-oci
```

Для интерактивного shell может потребоваться terminal и соответствующий process config. После завершения проверь `sudo runc list` и удали только созданный учебный runtime state. Не выполняй этот эксперимент на production host.

[[00 — Dashboard]]

