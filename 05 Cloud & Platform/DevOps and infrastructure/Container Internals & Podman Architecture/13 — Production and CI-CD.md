---
title: "13 — Production and CI-CD"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 13 — Production and CI-CD

## Цель

Спроектировать доставку и эксплуатацию.

## Проблема и теория

Pipeline собирает image, сканирует, создаёт SBOM, публикует digest и развёртывает на целевой платформе. Quadlet подходит для одного хоста с systemd, Kubernetes нужен при требованиях к scheduling и управлению кластером. Caddy/NGINX завершает TLS и проксирует HTTP.

## Внутреннее устройство

Jenkins, Azure DevOps и GitHub Actions могут запускать Podman CLI при наличии Linux runner и нужных прав. Отделяй build identity от deploy identity. Rolling update требует нескольких экземпляров и контроля readiness, одиночный systemd restart даёт downtime.

## Практическая лабораторная

Составь pipeline для API, закрепи image digest, опиши rollback на предыдущий digest. Сними backup PostgreSQL и восстанови в отдельную БД. Сравни deployment на Quadlet и Kubernetes.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
podman build -t localhost/course-api:dev .
podman image inspect localhost/course-api:dev
# Для отдельной учебной БД:
# pg_dump -Fc -f course.dump course_db
```

## Production и безопасность

Не выдавай runner доступ к production socket без контроля. Планируй backward-compatible migrations и восстановление данных.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Как откатить image без отката несовместимой миграции? Когда достаточно Quadlet?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://buildah.io/)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Пример pipeline

Сборка → unit tests → image build → scan → SBOM → sign → publish digest → deploy → readiness → rollback при ошибке. Build runner не должен иметь доступ к production secrets. В deploy stage используй отдельную identity с минимальными правами.

Для Jenkins и Azure DevOps запускай команды на Linux agent с Podman. Для GitHub Actions проверь доступность Podman на runner и storage permissions. Сохраняй digest как artifact и проверяй совместимость миграций перед обновлением.

[[00 — Dashboard]]

