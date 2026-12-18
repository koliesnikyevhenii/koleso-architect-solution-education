---
title: "Container Internals — Cheat Sheet"
status: reference
estimated_hours: 1
---

# 17 — Cheat Sheet

## Lifecycle и диагностика

```bash
podman version
podman info --debug
podman ps -a
podman inspect course-web
podman logs course-web
podman stats --no-stream
podman events --since 10m --stream=false
podman top course-web
```

## Images и storage

```bash
podman images
podman image inspect docker.io/library/alpine:latest
podman volume ls
podman system df
skopeo inspect docker://docker.io/library/alpine:latest
```

## Rootless и сеть

```bash
podman unshare cat /proc/self/uid_map
podman network ls
podman network inspect course-net
ss -lnt
lsns
```

## systemd

```bash
systemctl --user daemon-reload
systemctl --user status course-api.service
journalctl --user -u course-api.service
```

## Практика

- [ ] Найди exit code и причину остановки контейнера.
- [ ] Покажи UID mapping и сетевой путь запроса.
- [ ] Объясни, какие команды меняют host state, и проверь имя ресурса перед удалением.

[[00 — Dashboard]]

