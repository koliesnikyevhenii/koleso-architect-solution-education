---
title: "11 — Quadlet and systemd"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 11 — Quadlet and systemd

## Цель

Управлять rootless сервисами через systemd.

## Проблема и теория

Quadlet generator читает .container, .network, .volume, .pod и .kube файлы и создаёт systemd services при reload. User units работают в user manager. journald хранит вывод сервиса, systemctl управляет lifecycle.

## Внутреннее устройство

Для rootless файлы можно разместить в ~/.config/containers/systemd. После daemon-reload запускай сгенерированный service. Секция Install задаёт подключение к target при генерации. Для старта без входа пользователя может потребоваться loginctl enable-linger с разрешением администратора.

```mermaid
flowchart LR
  Quadlet[Quadlet files] --> Generator[systemd generator]
  Generator --> Unit[Generated service]
  Unit --> Podman[Podman]
```

## Практическая лабораторная

Создай course-web.container с образом nginx и PublishPort=127.0.0.1:18080:80, секциями [Container], [Service] Restart=always и [Install] WantedBy=default.target. Выполни команды и проверь журнал.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
mkdir -p ~/.config/containers/systemd
systemctl --user daemon-reload
systemctl --user start course-web.service
systemctl --user status course-web.service
journalctl --user -u course-web.service
```

## Production и безопасность

Проверь поддержку Quadlet в Debian package. Не включай linger для чужого пользователя. При ошибках генерации проверяй journal user manager и podman system generator.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Почему сгенерированный unit не редактируют вручную? Чем linger отличается от Restart?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://docs.podman.io/en/stable/markdown/podman-systemd.unit.5.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Пример Quadlet

Файл `course-web.container` в `~/.config/containers/systemd`

```ini
[Container]
Image=docker.io/library/nginx:stable
PublishPort=127.0.0.1:18080:80

[Service]
Restart=on-failure

[Install]
WantedBy=default.target
```

После изменения выполняй daemon-reload и restart соответствующего service. Generated units создаются generator при загрузке конфигурации. Для старта без login session администратор может настроить linger. Проверь reboot в согласованное время.

[[00 — Dashboard]]

