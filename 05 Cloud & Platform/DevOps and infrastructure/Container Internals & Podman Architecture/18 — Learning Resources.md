---
title: "Container Internals — Learning Resources"
status: reference
estimated_hours: 1
---

# 18 — Learning Resources

## Порядок чтения

1. [Podman documentation](https://docs.podman.io/) и [Podman](https://podman.io/) для CLI, rootless, networking и Quadlet.
2. [Linux namespaces](https://man7.org/linux/man-pages/man7/namespaces.7.html), [cgroups v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) и [kernel docs](https://www.kernel.org/doc/html/latest/).
3. [OCI specs](https://github.com/opencontainers) для image, runtime и distribution.
4. [containerd](https://containerd.io/), [CRI-O](https://cri-o.io/) и [Kubernetes](https://kubernetes.io/docs/) для runtime integration.
5. [Buildah](https://buildah.io/) и [Skopeo](https://github.com/containers/skopeo) для build и переноса образов.
6. [systemd](https://systemd.io/) и [Docker docs](https://docs.docker.com/) для unit lifecycle и сравнения.
7. [.NET documentation](https://learn.microsoft.com/dotnet/) и [OpenTelemetry](https://opentelemetry.io/docs/) для application runtime и telemetry.

## Совместимость

Проверяй документацию установленной версии через `podman --version` и `man podman-systemd.unit`. Stable docs могут опережать Debian repository. `podman generate systemd` помечен deprecated в документации Podman, для новых units используй Quadlet. Возможности kube play и generate зависят от версии.

[[00 — Dashboard]]

