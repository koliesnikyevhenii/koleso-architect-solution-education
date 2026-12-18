[[04 — Compute — EC2, ECS, EKS, Lambda|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Базы данных — RDS, Aurora, DynamoDB, ElastiCache]]

# Урок 5 — Storage: S3, EBS, EFS

> [!summary] Коротко
> Три модели хранения: **объектная** (S3 — региональная, 11 девяток долговечности, бесконечная, по HTTP), **блочная** (EBS — диск одного инстанса в одной AZ), **файловая** (EFS — общий NFS для многих Linux-клиентов в нескольких AZ; FSx — для Windows/SMB, Lustre, NetApp, OpenZFS). Архитектор выбирает по **паттерну доступа** и экономит на **классах хранения S3 и lifecycle-правилах** — это отдельный большой кусок 4-го домена экзамена. Для .NET-приложений главное правило: файлы — в S3 через presigned URL, а не через файловую систему контейнера.

**SAA-домены:** 3 (High-Performing), 4 (Cost), 1 (шифрование и доступ к S3). **⏱️ 2.5 ч**

## Цель

- Подобрать класс S3 и lifecycle-политику под реальный профиль доступа.
- Знать механизмы защиты данных S3: Block Public Access, bucket policy, шифрование, versioning, Object Lock, репликация.
- Различать EBS-типы (gp3/io2/st1/sc1) и когда нужен EFS/FSx.
- Сделать загрузку/скачивание счетов в OrderFlow через presigned URL.

## Термины

- **Bucket / object / key / prefix** — контейнер / объект до 50 ТБ ⚠️ (ранее 5 ТБ; проверь текущий лимит) / полный путь / «папка» как часть ключа.
- **Strong read-after-write consistency** — S3 с 2020 года сразу отдаёт записанное.
- **Storage classes** — Standard, Intelligent-Tiering, Standard-IA, One Zone-IA, Glacier Instant Retrieval, Glacier Flexible Retrieval, Glacier Deep Archive; плюс **S3 Express One Zone** (однозначные мс, directory buckets).
- **Lifecycle rule** — переход между классами и удаление по возрасту/префиксу/тегу.
- **Versioning / MFA Delete / Object Lock** — история версий / защита удаления / WORM (governance/compliance mode) для регуляторики.
- **CRR / SRR** — cross-/same-region replication (требует versioning).
- **Presigned URL** — временная ссылка с подписью от имени того, кто её выдал.
- **gp3 / io2 Block Express / st1 / sc1** — SSD general purpose (IOPS и throughput настраиваются отдельно) / SSD для БД с высокими IOPS / HDD throughput / HDD cold.
- **Instance store** — эфемерный локальный NVMe, данные теряются при stop.

## Теория

### Классы S3 — таблица выбора

| Класс | Доступ | Мин. срок | Плата за извлечение | AZ | Типичный кейс |
|---|---|---|---|---|---|
| Standard | частый | — | нет | ≥3 | активные данные, медиа сайта |
| Intelligent-Tiering | непредсказуемый | — | нет (плата за мониторинг объектов) | ≥3 | «не знаем профиль» — дефолт для озёр данных |
| Standard-IA | редкий, но мгновенно | 30 дн | да | ≥3 | бэкапы, старые счета |
| One Zone-IA | редкий, можно пересоздать | 30 дн | да | 1 | вторичные копии, миниатюры |
| Glacier Instant Retrieval | раз в квартал, мс | 90 дн | да | ≥3 | архив медицинских снимков |
| Glacier Flexible Retrieval | минуты–часы | 90 дн | да | ≥3 | архив с допустимым ожиданием |
| Glacier Deep Archive | 12–48 ч | 180 дн | да | ≥3 | 7–10 лет хранения по закону |
| Express One Zone | сверхнизкая задержка | — | — | 1 | ML-тренировки, аналитика, временные данные |

Мелкие объекты (< 128 КБ) в IA/Intelligent-Tiering не тиражируются выгодно — минимальный оплачиваемый размер ⚠️. Поэтому lifecycle на миллионах крошечных файлов может **увеличить** счёт.

```mermaid
flowchart LR
    U[Upload счёта] --> STD[Standard]
    STD -- 30 дней --> IA[Standard-IA]
    IA -- 365 дней --> GIR[Glacier Instant Retrieval]
    GIR -- 7 лет --> DEL[Expire]
    STD -. noncurrent versions 30 дн .-> X[Delete old versions]
```

### Безопасность S3

1. **Block Public Access** на уровне аккаунта — включено, исключения только осознанно (и лучше никогда: статику отдаёт CloudFront с OAC).
2. **Object Ownership = Bucket owner enforced** — ACL отключены, всё управляется политиками.
3. **Шифрование**: SSE-S3 по умолчанию для всех новых объектов; **SSE-KMS** — когда нужен аудит и контроль доступа к ключу (урок 10), с **S3 Bucket Keys** для снижения числа KMS-запросов; DSSE-KMS — двойное шифрование для строгих требований.
4. **Bucket policy**: требовать TLS (`aws:SecureTransport`), ограничить доступ через VPC endpoint (`aws:SourceVpce`) или организацию (`aws:PrincipalOrgID`).
5. **Versioning + Object Lock** — защита от ransomware и случайного удаления.
6. **Macie** — поиск PII в бакетах.

### Производительность S3

- Масштабируется по префиксам: ≥ 3 500 PUT/COPY/POST/DELETE и 5 500 GET/HEAD в секунду **на префикс**.
- **Multipart upload** — для файлов > 100 МБ (обязательно > 5 ГБ), параллельные части, повтор части без повтора всего файла.
- **Transfer Acceleration** — загрузка издалека через edge CloudFront.
- **Byte-range fetches** — параллельное скачивание частей.
- События: S3 Event Notifications → SQS/SNS/Lambda или **EventBridge** (больше фильтров, много подписчиков).

### EBS, EFS, FSx

| | EBS | EFS | FSx for Windows | FSx for Lustre |
|---|---|---|---|---|
| Протокол | блочный | NFS v4 | SMB, AD-интеграция | Lustre (HPC) |
| Доступ | 1 инстанс (Multi-Attach — только io1/io2, спец. случаи) | тысячи клиентов | много Windows-клиентов | HPC/ML кластеры |
| Масштаб | AZ | регион (или One Zone) | AZ / Multi-AZ | AZ |
| Типичный кейс | диск ОС и БД на EC2 | общие медиа legacy-приложений, WordPress/Umbraco на Linux | legacy .NET Framework, IIS-ферма | обработка данных из S3 |

Для EBS: **gp3** по умолчанию (3 000 IOPS и 125 МБ/с базово, наращиваются независимо от размера — дешевле gp2); **io2 Block Express** — когда нужны десятки–сотни тысяч IOPS (Oracle/SQL Server на EC2). **Snapshots** инкрементальны, хранятся в S3, копируются между регионами — основа DR для EC2 (урок 11); **Data Lifecycle Manager** / AWS Backup автоматизируют их.

## Практика

Presigned URL для загрузки счёта и выдачи ссылки клиенту:

```csharp
using Amazon.S3;
using Amazon.S3.Model;

public sealed class InvoiceStorage(IAmazonS3 s3, IConfiguration cfg)
{
    private readonly string _bucket = cfg["Invoices:Bucket"]!;

    public string GetDownloadUrl(Guid orderId) =>
        s3.GetPreSignedURL(new GetPreSignedUrlRequest
        {
            BucketName = _bucket,
            Key = $"invoices/{orderId:N}.pdf",
            Verb = HttpVerb.GET,
            Expires = DateTime.UtcNow.AddMinutes(10),
            ResponseHeaderOverrides = { ContentDisposition = $"attachment; filename=invoice-{orderId:N}.pdf" }
        });

    public async Task PutAsync(Guid orderId, Stream pdf, CancellationToken ct)
    {
        await s3.PutObjectAsync(new PutObjectRequest
        {
            BucketName = _bucket,
            Key = $"invoices/{orderId:N}.pdf",
            InputStream = pdf,
            ContentType = "application/pdf",
            ServerSideEncryptionMethod = ServerSideEncryptionMethod.AWSKMS // ключ — default bucket encryption
        }, ct);
    }
}
```

> Presigned URL подписывается кредами того, кто его создал, и **не живёт дольше этих кредов**. Если подписывает task role с сессией на 1 ч, ссылка с `Expires` = 7 дней перестанет работать раньше. ⚠️ В SDK v4 есть и асинхронный `GetPreSignedURLAsync` — проверь, какой рекомендован.

Для больших файлов — `TransferUtility` (multipart автоматически):

```csharp
var tu = new Amazon.S3.Transfer.TransferUtility(s3);
await tu.UploadAsync(new Amazon.S3.Transfer.TransferUtilityUploadRequest
{
    BucketName = _bucket, Key = "exports/orders-2026-12.parquet", FilePath = localPath,
    PartSize = 16 * 1024 * 1024
}, ct);
```

Lifecycle в Terraform:

```hcl
resource "aws_s3_bucket_lifecycle_configuration" "invoices" {
  bucket = aws_s3_bucket.invoices.id
  rule {
    id     = "invoices-tiering"
    status = "Enabled"
    filter { prefix = "invoices/" }
    transition {
      days          = 30
      storage_class = "STANDARD_IA"
    }
    transition {
      days          = 365
      storage_class = "GLACIER_IR"
    }
    expiration { days = 2555 } # 7 лет
    noncurrent_version_expiration { noncurrent_days = 30 }
    abort_incomplete_multipart_upload { days_after_initiation = 7 }
  }
}
```

## Грабли

> [!warning] Незавершённые multipart uploads
> Брошенные части не видны в листинге, но оплачиваются. Правило `abort_incomplete_multipart_upload` — в каждом бакете.

> [!warning] Versioning без lifecycle для старых версий
> Включил versioning, приложение перезаписывает файл каждый час → через год хранишь 8 760 версий. Всегда `noncurrent_version_expiration`.

> [!warning] SSE-KMS и лимиты KMS
> Каждый GET/PUT с SSE-KMS — запрос к KMS; при высоком RPS упрёшься в квоты KMS и заплатишь за запросы. Включай **Bucket Key**.

> [!warning] Медиа Umbraco на EFS «потому что проще»
> EFS дороже S3 в разы за ГБ и медленнее на мелких файлах. Для Umbraco есть провайдер медиа в S3 (`Our.Umbraco.StorageProviders.AWSS3` ⚠️ community-пакет, проверь совместимость с версией Umbraco) — плюс CloudFront.

## 💡 Архитектор-угол

Хранилище — главный источник «тихих» расходов и утечек. Хороший стандарт для всех проектов агентства: модуль Terraform «бакет по умолчанию» с Block Public Access, bucket-owner-enforced, SSE-KMS + Bucket Key, TLS-only policy, versioning, lifecycle для noncurrent версий и multipart, тегами `project/env/owner` и логированием доступа при необходимости. Тогда разговор «а где у нас публичный бакет?» не возникает. Для данных с юридическим сроком хранения — Object Lock в compliance mode и отдельный аккаунт для бэкапов (урок 14).

## Самопроверка

> [!question]- Логи нужны 30 дней часто, потом редко, но мгновенно, и удалить через 5 лет. Самый дешёвый вариант?
> Lifecycle: Standard → (30 дн) Standard-IA или Glacier Instant Retrieval → expire через 5 лет. Если доступ «раз в квартал» — GIR дешевле IA.

> [!question]- Профиль доступа к объектам неизвестен и меняется. Какой класс?
> S3 Intelligent-Tiering — автоматически двигает объекты между уровнями без платы за извлечение.

> [!question]- Несколько Linux-инстансов в разных AZ должны читать и писать общие файлы. EBS, EFS или S3?
> EFS (общий POSIX NFS, multi-AZ). EBS привязан к инстансу и AZ; S3 — не файловая система (если приложение можно переписать на API — S3 дешевле).

> [!question]- Требование: данные бэкапов нельзя удалить или изменить 7 лет, даже администратору. Решение?
> S3 Object Lock в **compliance mode** с retention 7 лет (+ versioning). Governance mode администратор с правами может обойти.

> [!question]- Пользователи загружают видео по 2 ГБ напрямую из браузера. Как не гонять трафик через API?
> Presigned URL (для multipart — presigned для каждой части или presigned POST), загрузка прямо в S3; API только выдаёт URL и получает событие о завершении (S3 → EventBridge/SQS). При дальних пользователях — Transfer Acceleration.

## Задание

- [ ] Создать бакет `orderflow-invoices-<suffix>` с настройками «стандарта» из архитектор-угла.
- [ ] Реализовать `InvoiceStorage` и endpoint `GET /orders/{id}/invoice` → 302 на presigned URL.
- [ ] Добавить lifecycle-правило из практики, посчитать по калькулятору AWS, сколько стоит 1 млн счетов по 200 КБ за 7 лет с lifecycle и без.
- [ ] Включить S3 → EventBridge notifications (понадобится в уроке 07).
