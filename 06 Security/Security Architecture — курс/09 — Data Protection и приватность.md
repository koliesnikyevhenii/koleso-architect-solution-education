[[08 — Software Supply Chain Security|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Multi-tenant Isolation]]

# Урок 9 — Data Protection и приватность

> [!summary] Коротко
> Защита данных — это три вопроса: **какие данные у нас есть и насколько они чувствительны** (классификация), **как они защищены на каждом шаге жизненного цикла** (in transit, at rest, in use, в логах, в бэкапах, в промптах LLM) и **что требует закон** (GDPR для европейских пользователей, израильский Privacy Protection Law с **Amendment 13**, вступившей в силу 14.08.2025). Главный архитектурный приём — **минимизация**: данные, которых нет, нельзя украсть и не нужно защищать.

## Цель

Уметь классифицировать данные проекта, выбрать уровень шифрования (TDE, CMK, column-level, application-level), не допустить утечки PII в логи и LLM и заложить в архитектуру требования GDPR/Amendment 13.

## Термины

- **PII / personal data** — любые данные, по которым можно идентифицировать человека (имя, email, IP, cookie id).
- **Special categories / sensitive data** — здоровье, биометрия, религия, судимость и т.п.; в израильском праве Amendment 13 расширила понятие чувствительной информации ⚠️.
- **Controller / processor** — кто определяет цели обработки / кто обрабатывает по поручению (агентство часто — processor клиента).
- **DPA** — Data Processing Agreement с каждым processor (хостинг, LLM-провайдер, email-сервис).
- **DSAR** — запрос субъекта на доступ к своим данным; **right to erasure** — на удаление.
- **TDE** — Transparent Data Encryption: шифрование файлов БД целиком.
- **CMK** — customer-managed key: ключ шифрования в вашем Key Vault/KMS.
- **Always Encrypted** — шифрование колонок SQL Server/Azure SQL на стороне клиента; сервер не видит plaintext.
- **Blind index** — HMAC от значения для поиска по зашифрованному полю.
- **Pseudonymization / anonymization** — замена идентификатора (обратимо по ключу) / необратимое обезличивание.
- **LINDDUN** — threat modeling для privacy: Linking, Identifying, Non-repudiation, Detecting, Data disclosure, Unawareness, Non-compliance.

## Теория

### Классификация и уровни защиты

| Класс | Пример в Agency Portal | Минимальная защита |
|---|---|---|
| Public | Статьи, новости | Integrity (кто опубликовал) |
| Internal | Логи без PII, метрики | TLS, доступ по ролям |
| Confidential (PII) | Имя, email, телефон, адрес члена, история заявок | + TDE, маскирование в логах, DSAR/erasure, retention |
| Restricted | Номер удостоверения личности, данные о здоровье, платёжные данные | + column/application-level encryption, CMK, отдельный доступ, аудит каждого чтения; платежи — не хранить (токенизация у PSP) |

### Слои шифрования

```mermaid
flowchart TB
    T[In transit<br/>TLS 1.2+ везде, включая<br/>App→SQL, App→Redis, App→LLM] --> R1
    subgraph R1[At rest]
      P[Платформа: TDE / SSE<br/>защищает от кражи дисков]
      C[CMK: ключ в вашем Key Vault/KMS<br/>отзыв ключа = крипто-удаление]
      COL[Column-level: Always Encrypted<br/>DBA и бэкап не видят plaintext]
      APP[Application-level: envelope encryption<br/>даже компрометация БД не раскрывает]
    end
    P --> C --> COL --> APP
    R1 --> U[In use / вне БД:<br/>логи, кеш Redis, поисковый индекс,<br/>бэкапы, промпты LLM, экспорт в Excel]
```

Важно: каждый следующий слой защищает от **другого** атакующего. TDE не помогает против SQL injection (приложение читает данные расшифрованными), application-level encryption — помогает, но ломает поиск и сортировку. Выбор — по угрозам из threat model.

### Утечки «мимо базы»

Большинство инцидентов с PII — не взлом БД, а: логи с телом запроса, Application Insights с query string, Redis без TLS, поисковый индекс (Examine/AI Search) с приватными полями, дамп прод-базы на dev-стенде, CSV-выгрузка в почте, **промпты и ответы LLM**, сохраняемые провайдером или вашим логированием.

### Регуляторика (кратко, не юридическая консультация)

| Требование | GDPR | Израиль: Privacy Protection Law + Amendment 13 ⚠️ |
|---|---|---|
| Применимость | Субъекты в ЕС, независимо от места бизнеса | Базы данных в Израиле / израильские субъекты |
| Законное основание и прозрачность | Lawful basis, privacy notice | Уведомление о целях сбора, согласие; расширенные обязанности информирования |
| Ответственный | DPO при определённых условиях | **Обязательный DPO (privacy protection officer)** для ряда организаций (госорганы, брокеры данных, крупная обработка чувствительных данных/мониторинг) ⚠️ точные пороги — у юриста |
| Безопасность | Art. 32 «appropriate measures» | Data Security Regulations 2017 (уровни баз, требования к доступу, логированию, инцидентам) |
| Инциденты | Уведомление регулятора за 72 ч | Уведомление PPA о «серьёзных» инцидентах |
| Санкции | До 4% оборота / €20 млн | Amendment 13: административные штрафы (миллионы шекелей, с множителями за объём и чувствительность), приостановка обработки, уголовные расследования PPA ⚠️ |
| Трансграничная передача | Adequacy, SCC | Израиль имеет adequacy-решение ЕС (подтверждено в 2024) — передача ЕС→Израиль упрощена |

Для архитектора из этого следуют **технические** требования: инвентарь данных, retention, удаление по запросу (включая бэкапы и индексы), логирование доступа к чувствительным данным, процесс инцидентов, DPA со всеми processors (включая LLM-провайдера и его настройки retention/no-training).

## Практика

**Редакция PII в логах** — `Microsoft.Extensions.Compliance.Redaction` + классификация данных (⚠️ имена API сверить с документацией .NET 8+):

```csharp
public static class PortalTaxonomy
{
    public static DataClassification Personal => new("Portal", "Personal");
    public static DataClassification Restricted => new("Portal", "Restricted");
}
public sealed class PersonalAttribute() : DataClassificationAttribute(PortalTaxonomy.Personal);

public sealed record MemberContact(Guid MemberId, [property: Personal] string Email, [property: Personal] string Phone);

public static partial class Log
{
    [LoggerMessage(Level = LogLevel.Information, Message = "Contact updated")]
    public static partial void ContactUpdated(ILogger logger, [LogProperties] MemberContact contact);
}

builder.Logging.EnableRedaction();
builder.Services.AddRedaction(r =>
{
    r.SetHmacRedactor(o => { o.Key = cfg["Redaction:HmacKey"]; o.KeyId = 1; }, // ключ — из Key Vault
        new DataClassificationSet(PortalTaxonomy.Personal));                   // стабильный псевдоним: можно коррелировать
    r.SetRedactor<ErasingRedactor>(new DataClassificationSet(PortalTaxonomy.Restricted));
});
```

**Blind index** — поиск члена по номеру удостоверения без хранения plaintext:

```csharp
public sealed class SensitiveField(IDataProtectionProvider dp, byte[] indexKey)
{
    private readonly IDataProtector _protector = dp.CreateProtector("Portal.NationalId.v1");

    public (string Cipher, string Index) Protect(string nationalId)
    {
        var normalized = nationalId.Trim();
        var index = Convert.ToHexString(HMACSHA256.HashData(indexKey, Encoding.UTF8.GetBytes(normalized)));
        return (_protector.Protect(normalized), index);   // в БД: колонка cipher + индексируемая колонка index
    }
    public string Unprotect(string cipher) => _protector.Unprotect(cipher);
}
```

⚠️ Data Protection API рассчитан на короткоживущие данные (cookie, токены); для долговременного хранения ключи key ring не должны удаляться (настрой срок хранения и бэкап) — либо используй envelope encryption через KMS/Key Vault (урок 7).

**PII и LLM**: перед отправкой в модель — минимизация контекста (tool возвращает статус заявки, а не всю карточку члена), маскирование (Microsoft Presidio, Bedrock Guardrails sensitive information filters), запрет логирования полных промптов в проде либо логирование с редакцией, проверка настроек retention у провайдера ⚠️.

## Грабли

> [!warning] «Данные зашифрованы» = TDE
> TDE защищает от кражи дисков и бэкап-файлов, но не от SQL injection, IDOR и DBA. Уточняй, от какого атакующего защищает каждый слой.

> [!warning] Удаление по запросу не доходит до копий
> Удалили члена в Umbraco, но он остался в Examine-индексе, Redis, AI Search, логах, экспорте и векторной БД RAG. Нужна карта всех копий и процедура erasure.

> [!warning] Прод-дамп на dev
> Самый частый источник утечек в агентствах. Для разработки — синтетические или обезличенные данные; доступ к проду — по запросу и с аудитом.

> [!warning] Потерянный ключ = потерянные данные
> CMK и Data Protection key ring без бэкапа и soft-delete/purge protection — риск потерять всё. Purge protection в Key Vault включать обязательно.

## 💡 Архитектор-угол

Агентство обычно **processor**, клиент — **controller**. Это значит: архитектор отвечает за то, чтобы система технически позволяла клиенту выполнять свои обязанности (DSAR, erasure, retention, логирование доступа), и за то, чтобы все субподрядчики (хостинг, email, LLM) были в DPA. Сделай **data inventory** частью discovery каждого проекта — одна таблица «данные → где хранятся → класс → retention → кто processor». Она же отвечает на вопросы юристов клиента по Amendment 13 и GDPR. Для privacy-угроз дополни STRIDE методом LINDDUN.

## Самопроверка

> [!question]- От чего защищает TDE и от чего — нет?
> Защищает данные на дисках/в бэкап-файлах от физической кражи; не защищает от атак через приложение (SQL injection, IDOR) и от администратора БД.

> [!question]- Что такое blind index и зачем он?
> HMAC от нормализованного значения в отдельной колонке: позволяет искать по точному совпадению, не храня plaintext и не расшифровывая всю таблицу.

> [!question]- Когда вступила в силу Amendment 13 и что она добавила по контролю?
> 14 августа 2025; обязательный DPO для ряда организаций, расширенное понятие чувствительных данных, значительные административные штрафы и новые полномочия PPA.

> [!question]- Почему HMAC-редакция в логах лучше, чем просто `***`?
> Значение скрыто, но стабильный псевдоним позволяет коррелировать события одного пользователя при расследовании.

> [!question]- Какие копии данных нужно учесть при right to erasure?
> Основная БД, поисковые индексы, кеши, векторные хранилища RAG, логи, бэкапы (по политике retention), экспорт, данные у processors.

## Задание

- [ ] Составь `docs/security/data-inventory.md` для Agency Portal: каждое поле PII, класс, где хранится (включая индекс, Redis, RAG, логи), retention.
- [ ] Включи редакцию логов с HMAC для Personal и erase для Restricted.
- [ ] Реализуй blind index для одного restricted-поля.
- [ ] Напиши процедуру erasure члена по всем копиям и тест, что после неё поиск и RAG не находят данные.
- [ ] Добавь в threat model 3 угрозы по LINDDUN для AI-чата.
