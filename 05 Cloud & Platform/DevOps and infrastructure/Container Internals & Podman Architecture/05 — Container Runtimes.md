---
title: "05 — Container Runtimes"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 05 — Container Runtimes

## Цель

Различать runtime и orchestration layers.

## Проблема и теория

High-level runtime управляет image, snapshot и lifecycle. Low-level OCI runtime, например runc или crun, создаёт процесс по bundle. containerd предоставляет lifecycle и snapshot API, CRI plugin связывает его с Kubernetes. CRI-O реализует CRI для Kubernetes и вызывает OCI runtime.

## Внутреннее устройство

Docker Engine принимает запросы через dockerd и использует containerd. containerd-shim поддерживает связь с работающим контейнером независимо от перезапуска containerd. Podman использует libpod и conmon для мониторинга конкретного контейнера. CRI и OCI находятся на разных уровнях.

```mermaid
flowchart TB
  Kubelet --> CRI[CRI endpoint]
  CRI --> CRIO[CRI-O or containerd]
  CRIO --> OCI[runc or crun]
  OCI --> Process[Linux process]
```

## Практическая лабораторная

Нарисуй путь запуска Pod в Kubernetes и сравни его с podman run. На Debian проверь runtime, выбранный Podman.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
podman info --format '{{.Host.OCIRuntime.Name}}'
podman info --debug
command -v crun
command -v runc
```

## Production и безопасность

containerd и CRI-O не являются взаимозаменяемыми CLI. Конкретный runtime зависит от дистрибутива и конфигурации.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Чем CRI отличается от OCI Runtime Spec? Зачем нужен shim?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://containerd.io/docs/)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Сравнение путей запуска

```mermaid
flowchart TB
  D[Docker CLI] --> E[dockerd]
  E --> C[containerd]
  C --> S[containerd shim]
  S --> R[OCI runtime]
  P[Podman CLI] --> L[libpod]
  L --> M[conmon]
  L --> R
  R --> K[Linux kernel]
```

Схема показывает логические связи. Точные вызовы и monitor processes зависят от версии. Kubernetes kubelet обращается к CRI endpoint, который реализует containerd plugin или CRI-O. Ни Docker CLI, ни Podman CLI для этого не нужны.

[[00 — Dashboard]]

