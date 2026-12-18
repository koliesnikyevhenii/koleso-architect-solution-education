[[02 — Kerberos vs NTLM|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Kerberos Double Hop Problem]]

# Урок 3 — Service Principal Name (SPN)

> [!summary] Коротко
> **SPN** — уникальное имя экземпляра сервиса в Kerberos (`HTTP/web01.contoso.com`). Клиент просит у KDC ticket **для SPN**; KDC ищет в AD учётку, у которой этот SPN записан в атрибут `servicePrincipalName`, и шифрует ticket **её ключом**. Нет SPN или он на чужой учётке — Kerberos не работает.

## Цель

Уметь читать, регистрировать и отлаживать SPN для веб-приложений, SQL Server и сервисов на gMSA; понимать связь SPN ↔ учётка ↔ ключ.

## Термины

- **Service class** — тип сервиса: `HTTP`, `MSSQLSvc`, `HOST`, `CIFS`, `LDAP`…
- **servicePrincipalName** — многозначный атрибут объекта AD (user / computer / gMSA).
- **Computer account** — `WEB01$`, у неё автоматически есть `HOST/web01` и `HOST/web01.contoso.com`.
- **Service account** — доменная учётка, под которой работает сервис (`CONTOSO\svc-web`).
- **gMSA** (group Managed Service Account) — учётка, пароль которой генерирует и ротирует AD (240 символов).
- **Keytab** — файл с ключами учётки для Kerberos на Linux (аналог «знания пароля» сервисом).
- **Kerberoasting** — атака: запросить ticket для SPN и подбирать пароль service account офлайн.

## Теория

### Формат

```
serviceclass/host[:port][/servicename]

HTTP/web01.contoso.com            ← веб (и HTTP, и HTTPS)
HTTP/intranet.contoso.com         ← алиас сайта
MSSQLSvc/sql01.contoso.com:1433   ← SQL Server, порт
MSSQLSvc/sql01.contoso.com:INST1  ← именованный инстанс
HOST/web01.contoso.com            ← «всё на этой машине»
```

- Класс `HTTP` используется и для HTTPS — отдельного `HTTPS/` нет.
- `HOST` — алиас для многих встроенных классов (в т.ч. HTTP), поэтому сайт, работающий под **computer account** (`ApplicationPoolIdentity`, `NetworkService`) по имени машины, работает «из коробки».

### Как KDC использует SPN

```mermaid
flowchart LR
    C[Клиент открывает https://intranet.contoso.com] --> B[Строит SPN HTTP/intranet.contoso.com]
    B --> K[TGS-REQ в KDC]
    K --> L{Поиск в AD по servicePrincipalName}
    L -->|0 совпадений| E1[KDC_ERR_S_PRINCIPAL_UNKNOWN → fallback NTLM]
    L -->|2+ совпадения| E2[Дубль SPN → ошибка → fallback NTLM]
    L -->|1 учётка svc-web| T[Ticket шифруется ключом svc-web]
    T --> S{Сервис запущен под svc-web?}
    S -->|да| OK[Расшифровал → вход]
    S -->|нет| E3[KRB_AP_ERR_MODIFIED → 401]
```

Главное правило: **SPN должен быть на той учётке, под которой реально работает процесс, принимающий ticket.**

### Какое имя клиент кладёт в SPN

- Берётся **hostname из URL**, без порта (браузеры по умолчанию порт не добавляют).
- Если имя — **CNAME**, браузеры обычно разрешают его до A-записи и строят SPN по **каноническому** имени. Поэтому для алиасов сайтов используйте **A-записи**, либо регистрируйте SPN на конечное имя.
- По IP — Kerberos не используется (если явно не включено и SPN на IP не зарегистрирован).

### Кому вешать SPN

| Как работает сервис | Где SPN |
|---|---|
| IIS, пул `ApplicationPoolIdentity`, доступ по имени машины | Ничего не делать — `HOST/` на computer account |
| IIS, доступ по алиасу `intranet.contoso.com`, пул под machine | `HTTP/intranet.contoso.com` на `WEB01$` |
| IIS-ферма за балансировщиком | Пул под **одной** доменной учёткой / gMSA на всех нодах, SPN на ней, `useAppPoolCredentials="true"` |
| SQL Server под gMSA / service account | `MSSQLSvc/...` на этой учётке (SQL может регистрировать сам, если дать право) |
| ASP.NET Core на Linux (Kestrel) | SPN на service account + keytab на сервере |

## Практика

### setspn

```powershell
setspn -L CONTOSO\svc-web                      # список SPN учётки
setspn -Q HTTP/intranet.contoso.com            # кто владеет этим SPN
setspn -S HTTP/intranet.contoso.com CONTOSO\svc-web   # добавить с проверкой на дубль
setspn -D HTTP/intranet.contoso.com CONTOSO\WEB01$    # удалить
setspn -X                                       # найти дубли в домене
```

> [!tip] Используй `-S`, а не `-A`
> `-A` добавляет без проверки и легко создаёт дубликат.

### gMSA для пула IIS

```powershell
# один раз на домен
Add-KdsRootKey -EffectiveImmediately   # в лабе; в проде ждать репликации ~10 ч

New-ADServiceAccount -Name gmsa-web `
  -DNSHostName gmsa-web.contoso.com `
  -PrincipalsAllowedToRetrieveManagedPassword "WebServers" `
  -ServicePrincipalNames "HTTP/intranet.contoso.com"

# на каждом веб-сервере
Install-ADServiceAccount gmsa-web
Test-ADServiceAccount gmsa-web     # True
# пул IIS: Identity = CONTOSO\gmsa-web$  (пароль пустой)
```

### Linux / Kestrel: keytab

```powershell
# на Windows, админом домена
ktpass -princ HTTP/api.contoso.com@CONTOSO.COM -mapuser CONTOSO\svc-api `
  -pass * -crypto AES256-SHA1 -ptype KRB5_NT_PRINCIPAL -out api.keytab
```
```bash
# на Linux
export KRB5_KTNAME=/etc/api/api.keytab
klist -k $KRB5_KTNAME
```

### Проверка

```powershell
klist purge
klist get HTTP/intranet.contoso.com   # ошибка 0x7 = SPN не найден
```

## Грабли

> [!warning] Дубль SPN
> Один SPN на двух учётках → KDC не знает, чьим ключом шифровать → Kerberos ломается для всех. `setspn -X` регулярно.

> [!warning] SPN на машине, а пул — под доменной учёткой (или наоборот)
> Классика `401.1` и `KRB_AP_ERR_MODIFIED`. Либо перенеси SPN, либо включи `useAppPoolCredentials`.

> [!warning] Kerberoasting
> Любой доменный пользователь может запросить ticket для **любого** SPN. Если service account — пользователь со слабым паролем и RC4, пароль подбирают офлайн. Защита: **gMSA**, длинные пароли, только AES, мониторинг Event **4769** с RC4.

> [!tip] .NET-аналогия
> SPN — это **audience** в JWT: «для кого предназначен токен». Ключ service account — как signing/decryption key, которым ресурс проверяет токен.

## Самопроверка

> [!question]- Сайт работает по `http://web01`, но не по `http://intranet` (алиас). Почему?
> Для `web01` есть `HOST/web01` на computer account. Для `intranet` SPN нет → fallback на NTLM (или 401, если NTLM запрещён). Нужно `setspn -S HTTP/intranet.contoso.com <учётка пула>`.

> [!question]- Зачем отдельный SPN для HTTPS?
> Не нужен: класс `HTTP` покрывает оба протокола.

> [!question]- Что произойдёт, если один SPN висит на `WEB01$` и на `svc-web`?
> Дубликат — KDC вернёт ошибку, клиент откатится на NTLM. Найти — `setspn -X`.

> [!question]- Почему gMSA лучше обычной service account?
> Пароль 240 символов, ротация автоматически, его никто не знает → Kerberoasting бесполезен, нет «вечных» паролей в конфигурациях.

## Задание

- [ ] `setspn -L` для своей машины и для SQL service account в проекте (если есть доступ).
- [ ] Найти, по какому имени (A или CNAME) пользователи открывают ваш внутренний сайт.
- [ ] Записать: под какой учёткой работает каждый сервис цепочки web → API → SQL. Это понадобится в уроках 4–5.
