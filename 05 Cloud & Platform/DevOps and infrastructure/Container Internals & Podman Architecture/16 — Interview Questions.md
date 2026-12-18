---
title: "Container Internals — Interview Questions"
status: not-started
difficulty: advanced
estimated_hours: 3
---

# 16 — Interview Questions

Отвечай через механизм, пример и ограничения. После ответа предложи способ проверить предположение на Debian.

## 1. Что такое контейнер?

Процесс или группа процессов с ограниченной видимостью ресурсов и контролем ресурсов. Ядро общее с хостом, поэтому kernel vulnerabilities затрагивают границу изоляции.

- [ ] Могу объяснить и привести production пример.

## 2. Чем контейнер отличается от VM?

VM виртуализирует аппаратную среду и запускает гостевое ядро. Контейнер использует ядро хоста, обычно быстрее стартует, но имеет другую границу доверия.

- [ ] Могу объяснить и привести production пример.

## 3. Что делает docker run?

CLI отправляет запрос Docker Engine. Engine проверяет image, готовит filesystem и network, затем через containerd и OCI runtime запускает процесс.

- [ ] Могу объяснить и привести production пример.

## 4. Что делает podman run?

CLI вызывает libpod, которая готовит image, storage и network. OCI runtime создаёт процесс, conmon отслеживает его lifecycle.

- [ ] Могу объяснить и привести production пример.

## 5. Что означает daemonless?

Для обычного CLI не требуется единый постоянно работающий daemon. Отдельные monitor процессы и опциональный API service остаются возможны.

- [ ] Могу объяснить и привести production пример.

## 6. Где control plane контейнерного движка?

Компоненты, принимающие команды и управляющие lifecycle, относятся к control plane. Пакеты и файловые операции идут через kernel data path.

- [ ] Могу объяснить и привести production пример.

## 7. Почему контейнер может завершиться сразу?

Главный процесс завершился или не смог стартовать. Проверь exit code, logs, image command и события runtime.

- [ ] Могу объяснить и привести production пример.

## 8. Что такое namespace?

Механизм ядра, ограничивающий представление определённого ресурса. Разные виды namespace изолируют разные аспекты процесса.

- [ ] Могу объяснить и привести production пример.

## 9. Как работает PID namespace?

Процесс получает PID в отдельной иерархии. Первый процесс становится PID 1 и должен корректно обрабатывать сигналы и дочерние процессы.

- [ ] Могу объяснить и привести production пример.

## 10. Что изолирует mount namespace?

Таблицу монтирования. Само наличие namespace не создаёт новую файловую систему и не отменяет права доступа.

- [ ] Могу объяснить и привести production пример.

## 11. Что изолирует network namespace?

Интерфейсы, routes, sockets и сетевые настройки. Связность между namespaces требует отдельной настройки.

- [ ] Могу объяснить и привести production пример.

## 12. Как работает user namespace?

UID/GID внутри отображаются на идентификаторы снаружи. Root внутри namespace может не иметь root-привилегий в host namespace.

- [ ] Могу объяснить и привести production пример.

## 13. Для чего UTS и IPC?

UTS изолирует hostname и domain name, IPC — System V IPC и POSIX message queues. Они не заменяют сетевую изоляцию.

- [ ] Могу объяснить и привести production пример.

## 14. Что делают clone, unshare и setns?

clone создаёт процесс с выбранными атрибутами, unshare отделяет namespaces текущего процесса, setns присоединяет к существующему при наличии прав.

- [ ] Могу объяснить и привести production пример.

## 15. Зачем /proc и /sys?

/proc представляет процессы и kernel interfaces, /sys раскрывает sysfs. Доступные данные зависят от mounts, namespaces и permissions.

- [ ] Могу объяснить и привести production пример.

## 16. Что такое cgroups?

Иерархия групп процессов для учёта и управления ресурсами. CPU, memory, io и pids имеют отдельные controllers.

- [ ] Могу объяснить и привести production пример.

## 17. Чем cgroups v2 отличаются от v1?

v2 использует unified hierarchy и согласованную модель controllers. Проверяй доступность и делегирование на конкретном хосте.

- [ ] Могу объяснить и привести production пример.

## 18. Что такое CPU throttling?

При исчерпании quota группа временно не получает CPU. Это увеличивает latency, даже если средняя загрузка кажется небольшой.

- [ ] Могу объяснить и привести production пример.

## 19. Почему OOM возможен при свободной памяти хоста?

memory limit группы может быть исчерпан раньше host RAM. Проверь memory.events, container exit status и kernel logs.

- [ ] Могу объяснить и привести production пример.

## 20. Как лимиты влияют на .NET GC?

Runtime учитывает доступные ресурсы в поддерживаемых конфигурациях. GC heap делит лимит с native memory, stacks и buffers, поэтому измеряй RSS и GC отдельно.

- [ ] Могу объяснить и привести production пример.

## 21. Что такое OCI Image Spec?

Стандарт структуры image, включая manifest, config и layers. Он обеспечивает обмен между совместимыми инструментами.

- [ ] Могу объяснить и привести production пример.

## 22. Что такое OCI Runtime Spec?

Определяет bundle и параметры запуска процесса. Runtime читает config.json и создаёт процесс с заданными Linux settings.

- [ ] Могу объяснить и привести production пример.

## 23. Чем Distribution Spec отличается от Image Spec?

Distribution описывает передачу manifests и blobs через registry API. Image Spec описывает сами артефакты.

- [ ] Могу объяснить и привести production пример.

## 24. Чем digest отличается от tag?

Digest идентифицирует содержимое по хэшу, tag является изменяемой ссылкой. Для воспроизводимости фиксируй digest.

- [ ] Могу объяснить и привести production пример.

## 25. Что такое image index?

Объект, ссылающийся на manifests разных платформ. Клиент выбирает подходящий по OS и architecture.

- [ ] Могу объяснить и привести production пример.

## 26. Что такое OCI bundle?

Каталог с runtime config.json и rootfs. Его готовят из image перед запуском low-level runtime.

- [ ] Могу объяснить и привести production пример.

## 27. Чем containerd отличается от runc?

containerd управляет image и lifecycle через API, runc запускает OCI bundle. Между ними используется shim для жизненного цикла.

- [ ] Могу объяснить и привести production пример.

## 28. Что делает CRI-O?

Реализует Kubernetes CRI и управляет контейнерами через OCI runtime. Его выбирают как runtime integration для kubelet.

- [ ] Могу объяснить и привести production пример.

## 29. Что такое CRI?

API между kubelet и runtime service. Он описывает операции с pod sandboxes, containers и images.

- [ ] Могу объяснить и привести production пример.

## 30. Зачем containerd-shim?

Поддерживает связь с контейнерным процессом и его IO независимо от lifecycle daemon containerd. Конкретная реализация зависит от runtime.

- [ ] Могу объяснить и привести production пример.

## 31. Что делает conmon?

Мониторит контейнерный процесс для Podman, помогает с logs, exit status и lifecycle. Он может оставаться после завершения CLI.

- [ ] Могу объяснить и привести production пример.

## 32. Чем libpod отличается от Podman CLI?

libpod содержит логику управления контейнерами и pods. CLI предоставляет пользовательский интерфейс к этой логике.

- [ ] Могу объяснить и привести production пример.

## 33. Когда нужен Podman socket?

Для API clients и совместимых инструментов. Доступ к socket позволяет управлять контейнерами пользователя, поэтому ограничивай доступ.

- [ ] Могу объяснить и привести production пример.

## 34. Что такое Podman Machine?

Управляемая Linux VM для платформ без Linux kernel. На Debian Podman обычно работает непосредственно на Linux.

- [ ] Могу объяснить и привести production пример.

## 35. Чем Podman Compose отличается от Docker Compose?

podman compose вызывает внешний Compose provider. Проверяй выбранный provider, API compatibility и поддержку конкретных полей.

- [ ] Могу объяснить и привести production пример.

## 36. Для чего Buildah?

Для сборки OCI images с Dockerfile/Containerfile или командами. Он может использовать общий storage с Podman при совместимой конфигурации.

- [ ] Могу объяснить и привести production пример.

## 37. Для чего Skopeo?

Для инспекции и копирования images между transports и registries. Запуск контейнера для копирования не требуется.

- [ ] Могу объяснить и привести production пример.

## 38. Как работает rootless Podman?

Создаёт user namespace и отображает UID/GID на host IDs. Доступ к ресурсам ограничен правами пользователя и делегированием.

- [ ] Могу объяснить и привести production пример.

## 39. Зачем subuid и subgid?

Они выделяют диапазоны subordinate IDs для отображения пользователей контейнера. Неверная настройка вызывает ошибки unpack и permissions.

- [ ] Могу объяснить и привести production пример.

## 40. Почему bind mount даёт permission denied?

Проверь mapping UID/GID, ownership, mode и MAC policy. Изменяй права только учебного каталога и избегай chmod 777.

- [ ] Могу объяснить и привести production пример.

## 41. Что делает podman unshare?

Запускает команду в user namespace Podman. Полезно для просмотра mapping и управления ownership rootless storage.

- [ ] Могу объяснить и привести production пример.

## 42. Что такое pasta?

Инструмент userspace networking для rootless namespaces. Параметры и поведение зависят от версии Podman и pasta.

- [ ] Могу объяснить и привести production пример.

## 43. Когда нужен slirp4netns?

Это альтернативный userspace network backend для rootless режима. Сравни доступность и характеристики на своём хосте.

- [ ] Могу объяснить и привести production пример.

## 44. Зачем fuse-overlayfs?

Предоставляет overlay filesystem через FUSE, когда native overlay недоступен для rootless storage. Проверяй поддержку ядра и storage driver.

- [ ] Могу объяснить и привести production пример.

## 45. Что такое OverlayFS?

Объединяет lower layers и writable upper layer в видимую файловую систему. Изменение файла из lower может вызвать copy-up.

- [ ] Могу объяснить и привести production пример.

## 46. Что такое copy-on-write?

При изменении разделяемого содержимого создаётся writable копия. Это экономит место до записи и может увеличить стоимость первой записи.

- [ ] Могу объяснить и привести production пример.

## 47. Что такое writable layer?

Изменения файлов конкретного контейнера. При удалении контейнера слой теряется, если данные не вынесены в volume или bind mount.

- [ ] Могу объяснить и привести production пример.

## 48. Named volume или bind mount?

Volume управляется движком и удобен для portable storage. Bind mount явно связывает host path и требует контроля прав и расположения.

- [ ] Могу объяснить и привести production пример.

## 49. Как улучшить .NET image?

Используй multi-stage build, runtime image нужной архитектуры и .dockerignore. Измерь размер и startup, сохрани необходимые globalization и diagnostics компоненты.

- [ ] Могу объяснить и привести production пример.

## 50. Что такое chiseled image?

Минимальный runtime image с ограниченным набором пакетов. Диагностика и зависимости приложения требуют отдельного планирования.

- [ ] Могу объяснить и привести production пример.

## 51. Что такое build cache?

Повторное использование результатов сборки при неизменных входах. Расположение COPY и restore влияет на invalidation слоёв.

- [ ] Могу объяснить и привести production пример.

## 52. Как работает bridge network?

Контейнерные interfaces подключены к bridge, маршрутизация и NAT зависят от backend. Rootless сеть может использовать userspace forwarding.

- [ ] Могу объяснить и привести production пример.

## 53. Что делает veth pair?

Создаёт пару virtual interfaces, передающих пакеты друг другу. Один конец можно поместить в другой network namespace.

- [ ] Могу объяснить и привести production пример.

## 54. Почему localhost не ведёт к Redis?

localhost относится к текущему network namespace. Используй DNS имя сервиса в общей контейнерной сети.

- [ ] Могу объяснить и привести production пример.

## 55. Что делает port publishing?

Связывает host address и port с container port через сетевой механизм движка. Привязывай учебные порты к loopback.

- [ ] Могу объяснить и привести production пример.

## 56. Для чего Netavark и Aardvark DNS?

Netavark управляет сетевой конфигурацией, Aardvark DNS предоставляет разрешение имён в поддерживаемых сетях. Проверяй backend через podman info.

- [ ] Могу объяснить и привести production пример.

## 57. Чем host networking отличается от bridge?

Процесс использует сетевой namespace хоста. Это упрощает некоторые сетевые сценарии и уменьшает изоляцию портов.

- [ ] Могу объяснить и привести production пример.

## 58. Что такое pod?

Группа контейнеров с общей сетевой средой и совместным lifecycle. Контейнеры могут обращаться друг к другу через localhost.

- [ ] Могу объяснить и привести production пример.

## 59. Что делает infra container?

Удерживает общие namespaces pod. Его наличие и настройка зависят от режима запуска.

- [ ] Могу объяснить и привести production пример.

## 60. Что такое sidecar?

Дополнительный контейнер, обслуживающий основное приложение, например proxy. Он разделяет часть ресурсов pod и влияет на lifecycle.

- [ ] Могу объяснить и привести production пример.

## 61. Что делает podman kube play?

Запускает поддерживаемые объекты из Kubernetes YAML в Podman. Совместимость ограничена реализацией и версией.

- [ ] Могу объяснить и привести production пример.

## 62. Чем Kubernetes отличается от Podman pod?

Kubernetes добавляет cluster scheduling, controllers и reconciliation. Podman управляет локальными pods.

- [ ] Могу объяснить и привести production пример.

## 63. Что такое Quadlet?

Файлы декларативного описания контейнеров, из которых systemd generator создаёт services. Изменения применяются через daemon-reload.

- [ ] Могу объяснить и привести production пример.

## 64. Где хранить rootless Quadlet?

Обычно в ~/.config/containers/systemd. Проверь пути и поддержку типов файлов в документации установленной версии.

- [ ] Могу объяснить и привести production пример.

## 65. Для чего loginctl enable-linger?

Позволяет user manager работать без активной login session. Включение требует соответствующих прав и решения администратора.

- [ ] Могу объяснить и привести production пример.

## 66. Что делает Restart=always?

systemd перезапускает завершившийся service согласно политике. Это не заменяет readiness checks и мониторинг зависимости.

- [ ] Могу объяснить и привести production пример.

## 67. Что такое Linux capabilities?

Разделение полномочий root на отдельные права. Удаляй ненужные capabilities и избегай privileged режима.

- [ ] Могу объяснить и привести production пример.

## 68. Для чего seccomp?

Фильтрует системные вызовы по policy. Слишком строгий профиль может нарушить работу runtime приложения.

- [ ] Могу объяснить и привести production пример.

## 69. Что делают AppArmor и SELinux?

Применяют mandatory access control policies к процессам и объектам. Диагностируй denial через audit logs.

- [ ] Могу объяснить и привести production пример.

## 70. Зачем read-only rootfs?

Уменьшает возможность изменения файлов контейнера. Для нужных временных файлов выдели ограниченные writable mounts.

- [ ] Могу объяснить и привести production пример.

## 71. Что такое SBOM?

Перечень компонентов software artifact. Он помогает искать уязвимые зависимости, но требует актуальной обработки.

- [ ] Могу объяснить и привести production пример.

## 72. Что подтверждает Cosign?

Подпись связывает digest с доверенной identity или ключом. Проверка требует правильной trust policy.

- [ ] Могу объяснить и привести production пример.

## 73. Почему опасен container socket?

Клиент может управлять контейнерами в пределах полномочий сервиса. Ограничивай доступ и не публикуй socket в сеть.

- [ ] Могу объяснить и привести production пример.

## 74. Когда выбрать Quadlet?

Для небольшого числа сервисов на одном Linux host с systemd. Для кластерного scheduling и автоматического размещения нужна другая платформа.

- [ ] Могу объяснить и привести production пример.

## 75. Как откатывать deployment?

Храни предыдущий image digest и совместимую конфигурацию. Учитывай миграции БД, health checks и время восстановления.

- [ ] Могу объяснить и привести production пример.

## 76. Как сделать backup PostgreSQL?

Используй согласованный logical dump или подходящий physical backup. Регулярно восстанавливай в отдельную БД и проверяй данные.

- [ ] Могу объяснить и привести production пример.

## 77. Что измерять в контейнере?

CPU throttling, memory, OOM, IO, network, request latency и errors. Связывай host/container metrics с application traces.

- [ ] Могу объяснить и привести production пример.

## 78. Как диагностировать CrashLoop?

Проверь exit code, logs, events, env, mounts и limits. Воспроизведи с тем же digest и конфигурацией в изоляции.

- [ ] Могу объяснить и привести production пример.

## 79. Как расследовать сетевой отказ?

Проверь DNS, routes, listening socket, published port и firewall по пути запроса. Сравни network namespaces и backend config.

- [ ] Могу объяснить и привести production пример.

## 80. Что даёт OpenTelemetry?

Единая модель instrumentation для traces, metrics и logs. Collector принимает и экспортирует telemetry, backend хранит и показывает данные.

- [ ] Могу объяснить и привести production пример.

## 81. Как организовать безопасный CI/CD?

Изолируй runner, собирай и сканируй image, подписывай digest и используй ограниченную deploy identity. Проверяй readiness и rollback.

- [ ] Могу объяснить и привести production пример.

## 82. Как выбрать Docker, Podman или Kubernetes?

Сравни требования к host management, rootless, ecosystem, cluster scheduling и эксплуатации. Kubernetes работает с runtime через CRI и может использовать CRI-O или containerd.

- [ ] Могу объяснить и привести production пример.


