## 🧠 HttpClient Best Practices в Minimal API (.NET)

### ✅ Базовый конфиг клиента

builder.Services.AddHttpClient("Payments", client =>  
{  
    client.BaseAddress = new Uri("https://payments.internal");  
      
    // Глобальный safety timeout (НЕ основной контроль)  
    client.Timeout = TimeSpan.FromSeconds(10);  
})  
.ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler  
{  
    // Ротация соединений (DNS, балансировка, стабильность)  
    PooledConnectionLifetime = TimeSpan.FromMinutes(5),  
});

---

## ⚙️ Вызов в endpoint

app.MapGet("/checkout/status", async (HttpClient http, CancellationToken ct) =>  
{  
    using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);  
  
    // 🎯 Пер-call budget (главный контроль времени)  
    cts.CancelAfter(TimeSpan.FromSeconds(2));  
  
    using var response = await http.GetAsync("/status", cts.Token);  
  
    response.EnsureSuccessStatusCode();  
  
    return Results.Ok(await response.Content.ReadAsStringAsync(ct));  
});

---

## 🔑 Главные принципы

### 1. ❗ Никогда не полагайся только на `HttpClient.Timeout`

- Это **глобальный fallback**
    
- Он:
    
    - плохо логируется
        
    - не контролируется гибко
        
    - кидает `TaskCanceledException` (неочевидно почему)
        

👉 Используй **CancellationToken + CancelAfter** как основной механизм

---

### 2. 🎯 Всегда задавай per-request timeout

cts.CancelAfter(TimeSpan.FromSeconds(2));

Почему:

- разные endpoints → разный SLA
    
- защищает от зависаний
    
- легко трейсить и логировать
    

---

### 3. 🔗 Всегда линковать токены

CancellationTokenSource.CreateLinkedTokenSource(ct);

Чтобы учитывать:

- отмену запроса клиентом
    
- shutdown приложения
    
- свой timeout
    

---

### 4. 🔄 `PooledConnectionLifetime` обязателен

PooledConnectionLifetime = TimeSpan.FromMinutes(5);

Решает:

- DNS изменения
    
- балансировку
    
- “залипшие” соединения
    

---

### 5. ⚖️ Правильная иерархия таймингов

CancellationToken (2s)   ← главный контроль  
HttpClient.Timeout (10s) ← fallback

👉 Всегда:

HttpClient.Timeout >= любой CancelAfter

---

### 6. 🧼 Dispose response

using var response = await http.GetAsync(...);

Почему:

- освобождает соединение в пул
    
- без этого → утечки сокетов
    

---

### 7. ❗ Не создавай HttpClient руками

❌ Плохо:

new HttpClient()

✅ Правильно:

IHttpClientFactory

---

### 8. 📉 Не делай слишком маленькие таймауты

Плохая идея:

CancelAfter(200ms)

Реалистично:

- internal API: **1–3 сек**
    
- внешние API: **3–10 сек**
    

---

### 9. 🧪 Обрабатывай отмену правильно

catch (OperationCanceledException) when (!ct.IsCancellationRequested)  
{  
    // timeout  
}

---

## 🧩 Шаблон для копипаста

app.MapGet("/example", async (HttpClient http, CancellationToken ct) =>  
{  
    using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);  
    cts.CancelAfter(TimeSpan.FromSeconds(2));  
  
    try  
    {  
        using var response = await http.GetAsync("/endpoint", cts.Token);  
        response.EnsureSuccessStatusCode();  
  
        return Results.Ok(await response.Content.ReadAsStringAsync(ct));  
    }  
    catch (OperationCanceledException) when (!ct.IsCancellationRequested)  
    {  
        return Results.Problem("Request timeout", statusCode: 504);  
    }  
});

---

## 💡 Итог

Если коротко:

- `CancellationToken + CancelAfter` → **контроль времени**
    
- `HttpClient.Timeout` → **страховка**
    
- `PooledConnectionLifetime` → **здоровье соединений**
    
- `IHttpClientFactory` → **must-have**

---

> [!tip] Глубже
> Полный курс по теме: [[Resilient HTTP Communication в .NET — курс/00 — Оглавление|Resilient HTTP Communication в .NET — курс]] (пул соединений, socket exhaustion, DNS, IHttpClientFactory, таймауты, Polly v8, Microsoft.Extensions.Http.Resilience).
