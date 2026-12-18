---
title: "12 — Container Security"
status: not-started
difficulty: advanced
estimated_hours: 1.5
course: "Container Internals & Podman Architecture"
---

# 12 — Container Security

## Цель

Применить least privilege и supply chain controls.

## Проблема и теория

Capabilities дробят полномочия root, seccomp ограничивает syscalls, AppArmor/SELinux применяют MAC policies. Read-only rootfs уменьшает поверхность записи. Rootless снижает последствия компрометации, сохраняя общую поверхность ядра.

## Внутреннее устройство

Image scanning ищет известные уязвимости, SBOM перечисляет компоненты, подпись подтверждает происхождение при проверке доверенного ключа. Trivy и Cosign требуют отдельной установки и настройки. Socket контейнерного API даёт управление контейнерами пользователя.

## Практическая лабораторная

Запусти непривилегированный тестовый образ с read-only rootfs и drop capabilities. Просканируй собственный .NET image, сгенерируй SBOM, подпиши учебным ключом и проверь подпись.

Команды для Debian. Сначала прочитай параметры через `--help` и используй отдельные имена ресурсов.

```bash
podman run --rm --read-only --cap-drop ALL --security-opt no-new-privileges docker.io/library/alpine:latest id
# После установки Trivy:
# trivy image localhost/course-api:dev
```

## Production и безопасность

Не публикуй API socket и secrets в image. Container escape изучай через модель угроз и меры защиты, обновления kernel/runtime и минимальные права.

Примени выводы к ASP.NET Core. Запиши границу ответственности приложения, runtime и хоста, а также наблюдаемый симптом при отказе.

## Контрольные вопросы

- [ ] Почему privileged опасен? Что подтверждает подпись образа?
- [ ] Объясни путь запроса или запуска процесса без подсказок.
- [ ] Назови ограничение выбранной конфигурации и способ его проверить.

## Критерии освоения

- [ ] Выполнил лабораторную в отдельном окружении.
- [ ] Сохранил наблюдения и команды воспроизведения.
- [ ] Могу объяснить механизм коллеге и назвать production trade-offs.

## Источники

- [Официальная документация](https://docs.podman.io/en/stable/markdown/podman-run.1.html)
- [Podman documentation](https://docs.podman.io/)
- [Linux manual pages](https://man7.org/linux/man-pages/)

### Проверка security posture

Начни с read-only rootfs, непривилегированного пользователя, drop capabilities и ограниченного network exposure. Для приложения с временными файлами выдели отдельный tmpfs. Проверь, что ограничения реально применились через inspect.

Сканер сообщает о известных CVE в компонентах image. Оцени reachability и обнови base image. SBOM и подпись привязывай к digest, проверяй identity подписанта и правила доверия в pipeline.

[[00 — Dashboard]]

