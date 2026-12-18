# Учебный стенд

Скопируй содержимое этой папки в ~/container-course. Инструкция находится в [[15 — Final Project]].

Стенд рассчитан на Linux, systemd user manager и Podman с Quadlet. Используются учебные image tags, их следует проверить и закрепить digest для воспроизводимой сборки. Пароли создаются через podman secret. Сервисы доступны снаружи только на loopback.

Перед запуском создай course-db-password и course-grafana-password через stdin для podman secret create. Собери image и установи Quadlet файлы по инструкции. Telemetry traces выводятся в журнал Collector, metrics доступны в Prometheus. Долговременное хранение metrics в этом учебном варианте отсутствует.

