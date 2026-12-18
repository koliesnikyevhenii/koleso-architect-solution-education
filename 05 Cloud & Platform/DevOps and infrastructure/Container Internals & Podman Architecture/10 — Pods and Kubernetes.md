---
title: "10 — Pods and Kubernetes"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 10 — Pods and Kubernetes

## Цель

Понять совместный lifecycle контейнеров.

## Проблема и теория

Pod объединяет контейнеры с общей сетью и портами, может разделять другие namespaces. Infra container удерживает namespaces. Sidecar обслуживает основной процесс, init container выполняется до основных containers при запуске.

## Внутреннее устройство

Podman умеет создавать и проигрывать часть Kubernetes YAML через kube play. Kubernetes добавляет controllers, scheduling, reconciliation и cluster networking. CRI-O или containerd связывает kubelet с runtime. Поддержка YAML и полей зависит от версии Podman.

```mermaid
flowchart TB
  Pod[Pod network namespace] --> API[API container]
  Pod --> Sidecar[Sidecar container]
  Pod --> Infra[Infra container]
```

## Практическая лабораторная

Создай pod с HTTP сервером и sidecar, сгенерируй YAML и изучи его. Проверь доступные команды kube generate/play в установленной версии. Разверни совместимый YAML в локальном Kubernetes.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
podman pod create --name course-pod -p 127.0.0.1:18080:80
podman run -d --pod course-pod --name course-http docker.io/library/nginx:stable
podman run -d --pod course-pod --name course-sidecar docker.io/library/alpine:latest sleep 3600
podman kube generate course-pod
podman pod rm -f course-pod
```

## Production и безопасность

Generated YAML проверяй перед применением. podman kube play не реализует весь Kubernetes API. Поддержка команд зависит от установленной версии.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Почему два контейнера в pod могут конфликтовать по портам? Что добавляет Kubernetes controller?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://docs.podman.io/en/stable/markdown/podman-kube-play.1.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Совместимость Kubernetes YAML

В pod контейнеры разделяют IP и пространство портов. Service и Deployment описывают объекты control plane Kubernetes. Podman kube play реализует поддерживаемую часть YAML локально, поэтому не обеспечивает cluster scheduling и reconciliation Kubernetes.

Сравни сгенерированный YAML с документацией установленной версии. Проверь, какие поля игнорируются и как обрабатываются volumes и secrets. При переносе в кластер отдельно настрой Service, probes и resource requests.

[[00 — Dashboard]]

