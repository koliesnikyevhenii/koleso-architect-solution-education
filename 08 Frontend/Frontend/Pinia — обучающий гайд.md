# Pinia — обучающий гайд

> [!summary] Коротко
> Pinia — официальная библиотека управления состоянием для Vue 3 и Nuxt. Store — это именованный реактивный объект (state + getters + actions), который живёт один на приложение (а в SSR — один на запрос). Реактивность даёт сам Vue: Pinia лишь организует `ref`/`computed`/функции в сущность с id, devtools, плагинами и SSR-гидрацией.

> [!tip] Парный гайд
> Для React-проектов: [[MobX — обучающий гайд]]. Сравнение двух моделей — в разделе [[#MobX ↔ Pinia]]. SSR-контекст — модуль [[11 - Theory|11 — Nuxt Integration SSR and Hydration]] курса Modern UI Architecture.

> [!info] Проверка фактов
> API Pinia и Nuxt сверены с pinia.vuejs.org (документация **Pinia v4.x**), nuxt.com/docs/4.x и prazdevs.github.io/pinia-plugin-persistedstate (v4.x) — **2026-12-18**. Пометка ⚠️ = написано по памяти, не сверено с документацией.

## Сначала уточним контекст

Pinia — не сервер, не кэш HTTP-запросов и не база данных. Это **клиентское (и SSR) состояние Vue-приложения**, к которому нужен доступ из нескольких компонентов. В Vue 3 любой `ref`/`reactive` уже реактивен, поэтому вопрос «нужен ли store» — это вопрос **общего состояния и его жизненного цикла**, а не реактивности.

Аналогия для .NET: компонентный `ref` — это поле ViewModel со `INotifyPropertyChanged`; Pinia store — это **зарегистрированный в DI сервис** со своим состоянием. В SPA он ведёт себя как *singleton*, в Nuxt SSR — как *scoped* (на HTTP-запрос). Именно эта разница и порождает большинство SSR-багов.

### Когда store нужен, а когда нет

| Ситуация | Где хранить |
|---|---|
| Состояние нужно одному компоненту (открыт ли dropdown) | `ref` в компоненте |
| Родитель ↔ 1–2 уровня детей | props / emits, `v-model` |
| Переиспользуемая логика без общего состояния (debounce, media query) | composable (`useXxx`) |
| Общее UI/workflow-состояние нескольких страниц: фильтры, корзина, wizard, текущий пользователь, настройки | **Pinia store** |
| Данные с сервера (списки, детали) с кэшем, refetch, инвалидацией | `useAsyncData`/`useFetch` (Nuxt) или TanStack Query — **не копировать в store без причины** |
| Состояние, которое должно жить в URL (фильтр, страница, сортировка) | query-параметры роутера; store может их читать |

Правило: **store — для того, что приложение знает о себе (UI/сессия/workflow); server cache — для того, что приложение знает о сервере.**

## Ядро Pinia

### Установка (Vue SPA)

```ts
// main.ts
import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";

createApp(App).use(createPinia()).mount("#app");
```

С Pinia v4 пакет `@vue/devtools-api` — обязательная peer-зависимость: `npm i pinia @vue/devtools-api`. v4 — ESM-only; публичный API совместим с v3 (по release notes v4 изменения только «технически ломающие»).

### Два синтаксиса: options store vs setup store

**Options store** — похоже на Options API (`data`/`computed`/`methods`):

```ts
// stores/todos.ts
import { defineStore } from "pinia";

export type Todo = { id: number; title: string; done: boolean };
export type Filter = "all" | "open" | "done";

export const useTodoStore = defineStore("todos", {
  state: () => ({
    todos: [] as Todo[],
    filter: "all" as Filter,
  }),
  getters: {
    visibleTodos(state): Todo[] {
      if (state.filter === "open") return state.todos.filter(x => !x.done);
      if (state.filter === "done") return state.todos.filter(x => x.done);
      return state.todos;
    },
    openCount: (state) => state.todos.filter(x => !x.done).length,
  },
  actions: {
    add(title: string) {
      this.todos.push({ id: Date.now(), title, done: false });
    },
    toggle(id: number) {
      const todo = this.todos.find(x => x.id === id);
      if (todo) todo.done = !todo.done;
    },
  },
});
```

**Setup store** — функция в стиле Composition API: `ref` = state, `computed` = getter, функция = action.

```ts
export const useTodoStore = defineStore("todos", () => {
  const todos = ref<Todo[]>([]);
  const filter = ref<Filter>("all");

  const visibleTodos = computed(() =>
    filter.value === "open" ? todos.value.filter(x => !x.done)
    : filter.value === "done" ? todos.value.filter(x => x.done)
    : todos.value);

  function add(title: string) {
    todos.value.push({ id: Date.now(), title, done: false });
  }

  function $reset() {          // в setup store $reset не встроен
    todos.value = [];
    filter.value = "all";
  }

  return { todos, filter, visibleTodos, add, $reset }; // вернуть ВСЁ состояние
});
```

| | Options store | Setup store |
|---|---|---|
| Порог входа | ниже, структура навязана | нужен Composition API |
| `$reset()` | встроен (вызывает `state()` заново) | пишешь сам |
| Composables внутри (`useRoute`, `inject`, VueUse, `watch`) | нет | да |
| Приватное состояние | нет | **нет** — всё state нужно вернуть, иначе ломаются SSR, devtools и плагины |
| Стаб actions в тестах | надёжно (внутренние вызовы через `this`) | внутренний вызов `increment()` из `incrementTwice()` обходит stub |

> [!tip] Что выбрать
> В команде договоритесь об одном стиле. Для Nuxt-проектов с composables чаще выбирают setup stores; options stores проще ревьюить новичкам. Значения из `inject()`/`useRoute()` можно использовать внутри setup store, но **не возвращать** — они не принадлежат store.

### Чтение в компоненте и `storeToRefs`

```vue
<script setup lang="ts">
const store = useTodoStore();
const { visibleTodos, filter } = storeToRefs(store); // state и getters — как refs
const { add, toggle } = store;                       // actions можно деструктурировать напрямую
</script>
```

Прямая деструктуризация `const { filter } = store` **ломает реактивность**: получишь снимок значения. Это классическая ошибка №1. `storeToRefs` пропускает actions и нереактивные поля, зато включает свойства, добавленные плагинами.

### Изменение состояния

- Напрямую: `store.filter = "open"` — разрешено (в отличие от строгого MobX `enforceActions`). В devtools это мутация типа `direct`.
- `$patch` объектом — несколько полей одной записью в devtools: `store.$patch({ filter: "open", page: 1 })`.
- `$patch` функцией — для операций с коллекциями: `store.$patch(s => { s.todos.push(t); s.filter = "all"; })`.
- `store.$state = {...}` не заменяет state целиком — внутри вызывает `$patch()`. Начальное состояние всего приложения (SSR) задаётся через `pinia.state.value`.
- `store.$reset()` — только options store (в setup — свой `$reset`).

> [!warning] Командное правило
> То, что прямое присваивание разрешено, не значит, что так надо делать отовсюду. Для бизнес-переходов (submit, approve, load) — **только actions**: их видно в `$onAction`, их проще тестировать и логировать. Прямое присваивание — для простых UI-полей вроде `filter`, привязанных через `v-model`.

### Подписки: `$subscribe` и `$onAction`

```ts
// реакция на изменение state (построено на Vue watch)
store.$subscribe((mutation, state) => {
  // mutation.type: 'direct' | 'patch object' | 'patch function'
  // mutation.storeId; mutation.payload — только для 'patch object'
  localStorage.setItem("todos-filter", state.filter);
}, { detached: true }); // не отписываться при unmount компонента; flush: 'sync' — на каждое изменение

// перехват actions: логирование, метрики, аудит
const unsubscribe = store.$onAction(({ name, store, args, after, onError }) => {
  const start = performance.now();
  after(result => console.debug(`${name} ok in ${performance.now() - start}ms`)); // ждёт Promise
  onError(error => console.warn(`${name} failed`, error));
}, true); // true = detached
```

По умолчанию обе подписки, созданные в `setup()` компонента, удаляются при его unmount. .NET-аналогия: `$onAction` — это middleware / `IPipelineBehavior` из MediatR вокруг команд; `$subscribe` — обработчик `PropertyChanged`.

Для точечной реакции на одно поле используй обычный `watch(() => store.filter, ...)` — `$subscribe` срабатывает на любую мутацию store.

## Асинхронные actions, loading и error

Actions могут быть `async`; Pinia не требует оборачивать код после `await` (MobX требует `runInAction`/`flow` при `enforceActions`). Состояние запроса лучше моделировать явно:

```ts
type Status = "idle" | "loading" | "success" | "error";

export const useTodoStore = defineStore("todos", () => {
  const todos = ref<Todo[]>([]);
  const filter = ref<Filter>("all");
  const status = ref<Status>("idle");
  const error = ref<string | null>(null);
  let requestId = 0; // не state — служебный счётчик (не возвращаем, на SSR не нужен)

  async function load() {
    const current = ++requestId;
    status.value = "loading";
    error.value = null;
    try {
      const data = await $fetch<Todo[]>("/api/todos"); // в Vue SPA — fetch/axios
      if (current !== requestId) return;               // ответ устарел (race)
      todos.value = data;
      status.value = "success";
    } catch (e) {
      if (current !== requestId) return;
      error.value = e instanceof Error ? e.message : "Unknown error";
      status.value = "error";
      throw e; // пусть вызывающий тоже узнает; $onAction увидит onError
    }
  }

  const isLoading = computed(() => status.value === "loading");
  return { todos, filter, status, error, isLoading, load /* , visibleTodos, add... */ };
});
```

Ключевые решения:

1. **Один `status` вместо пачки boolean** (`isLoading && isError` — невозможная комбинация исчезает). Это тот же приём, что discriminated union / state machine в C#.
2. **Защита от гонок** (`requestId` или `AbortController`): быстрый двойной клик по фильтру не должен показать старый ответ. Аналог `CancellationToken`.
3. **Ошибка в state + rethrow** — UI показывает ошибку, вызывающий может решить, что делать (toast, retry).
4. **Optimistic update**: в `toggle` сначала меняешь локально, затем PATCH на сервер, при ошибке откатываешь сохранённое значение.

> [!note] Но подумай дважды
> Весь этот код (status, error, race, retry, кэш) — ровно то, что `useAsyncData` / TanStack Query дают из коробки. Если store только загружает и хранит серверный список — это кандидат на перенос в server cache (см. [[#Архитектура: store vs компонент vs server cache]]).

## Композиция stores

Store может использовать другой store — вызови `useXxxStore()` **внутри** getter/action (или в теле setup store):

```ts
export const useCartStore = defineStore("cart", () => {
  const items = ref<CartItem[]>([]);
  async function checkout() {
    const auth = useAuthStore();           // вызов внутри action
    if (!auth.isAuthenticated) throw new Error("Login required");
    await $fetch("/api/orders", { method: "POST", body: items.value });
    items.value = [];
  }
  return { items, checkout };
});
```

Правила:

- **Без циклов в setup**: если A в теле setup читает state B, а B — state A, получишь бесконечную инициализацию. Взаимное использование допустимо только внутри actions/getters ⚠️ (формулировка по памяти из раздела «Composing Stores»).
- Направление зависимостей — как слои в Clean Architecture: `cart → auth`, но не наоборот. `auth` не должен знать о корзине; для «при logout очистить всё» используй событие/оркестрирующий action (`useSessionStore().logout()` вызывает `$reset` нужных stores).
- Один store на **bounded context/фичу** (`auth`, `cart`, `todosFilters`), а не «один гигантский `useAppStore`».

## Pinia в Nuxt 3/4 и SSR

### Подключение

```bash
npx nuxi@latest module add pinia   # добавит @pinia/nuxt и pinia
```

```ts
// nuxt.config.ts
export default defineNuxtConfig({
  modules: ["@pinia/nuxt"],
  pinia: { storesDirs: ["./stores/**"] }, // пути от корня; вложенные stores по умолчанию не находятся
});
```

Модуль auto-import'ит `defineStore`, `storeToRefs`, `usePinia`, `acceptHMRUpdate` и все stores из папки `stores` (в Nuxt 4 — `app/stores`).

### Модель жизни в SSR: scoped, а не singleton

На сервере Nuxt создаёт **новый экземпляр Pinia на каждый запрос**. После рендера `pinia.state.value` сериализуется в payload страницы (через `devalue`, как и остальной payload Nuxt), а на клиенте восстанавливается **до** первого `useStore()` — это и есть гидрация store.

Последствия:

- State должен быть **сериализуемым**: без классов с методами, функций, DOM-узлов, `Map` с объектными ключами ⚠️ (devalue поддерживает больше JSON — Date, Map, Set — но держись простых данных).
- **Не создавай state на уровне модуля** (`const cache = ref()` вне `setup`/store) — на сервере он общий для всех запросов → утечка данных одного пользователя другому и утечка памяти. Nuxt прямо предупреждает об этом. В .NET это ошибка «положили данные пользователя в singleton».
- `useStore()` вызывай в начале `setup`, в getters/actions или в местах, где Nuxt знает текущий app. В router guards / middleware вне инъекционного контекста передавай инстанс явно: `useStore(pinia)` (в Nuxt — `useNuxtApp().$pinia`).

### Загрузка данных в store при SSR

Рекомендация из документации Pinia для Nuxt — `callOnce`:

```vue
<script setup lang="ts">
const store = useTodoStore();
await callOnce("todos", () => store.load());                         // один раз на первый рендер
// await callOnce("todos", () => store.load(), { mode: "navigation" }); // + на каждую клиентскую навигацию (Nuxt ≥ 3.15)
</script>
```

Как работает `callOnce` (Nuxt ≥ 3.9): выполняется на сервере при SSR, на клиенте при гидрации **не повторяется** (факт выполнения хранится в payload), а данные приезжают вместе с гидрированным state Pinia. `callOnce` ничего не возвращает и **не предназначен для данных, которые нужно обновлять** — для этого `useAsyncData`/`useFetch`.

Альтернатива — `useAsyncData` с action, возвращающим данные ⚠️ (паттерн из сообщества, в доке Pinia примера нет):

```ts
const { status, refresh } = await useAsyncData("todos", () => store.load().then(() => true));
```

Тогда у тебя есть `status`/`refresh` от Nuxt, а данные — в store. Но это дублирование ответственности; чаще проще держать серверные данные прямо в `useAsyncData`.

### `useState` vs Pinia

| | `useState(key, init)` (Nuxt) | Pinia store |
|---|---|---|
| Что это | SSR-безопасный `ref` по ключу, гидрируется через payload | Именованный модуль state + getters + actions |
| Данные | только JSON-сериализуемые (без классов, функций, symbols) | сериализуемый state; actions/getters — код |
| Devtools, плагины, `$subscribe`, тесты с `@pinia/testing` | нет | да |
| Когда | 1–3 простых глобальных значения: тема, locale, флаг | доменная логика, несколько связанных полей, actions |

Паттерн для `useState`: обёртка-composable `export const useTheme = () => useState<"light" | "dark">("theme", () => "light")`. Для инициализации глобальных данных (конфиг сайта) Nuxt показывает `callOnce` в `app.vue` — это преемник `nuxtServerInit` из Nuxt 2.

### Hydration pitfalls

> [!warning] Типичные hydration mismatch из-за store
> - Начальный state зависит от браузера: `localStorage`, `window.innerWidth`, `Date.now()`, `Math.random()` → сервер отрисовал одно, клиент другое. Решение: значение по умолчанию на сервере, синхронизация в `onMounted`, или `skipHydrate`.
> - В setup store используешь `useLocalStorage` (VueUse): оберни возвращаемое значение в `skipHydrate(...)`, иначе серверный state перезапишет локальное значение при гидрации.
> - Возвращаешь из setup store несериализуемый ref (DOM-элемент) — на клиенте он всегда начнётся с `undefined`. Не возвращай такое из store.
> - `$fetch` в `setup` компонента без `useAsyncData`/`callOnce` → двойной запрос (сервер + клиент) и мерцание.
> - Персонализированные данные + кэширование страницы на CDN/ISR → store одного пользователя в HTML другого. Отключай кэш для персонализированных маршрутов.

```ts
import { defineStore, skipHydrate } from "pinia";
import { useLocalStorage } from "@vueuse/core";

export const usePrefsStore = defineStore("prefs", () => {
  const pageSize = useLocalStorage("pageSize", 20);
  return { pageSize: skipHydrate(pageSize) };
});
```

## Persistence: `pinia-plugin-persistedstate`

```bash
pnpm add pinia-plugin-persistedstate
```

```ts
// nuxt.config.ts
export default defineNuxtConfig({
  modules: ["@pinia/nuxt", "pinia-plugin-persistedstate/nuxt"],
  piniaPluginPersistedstate: { storage: "cookies", key: "app_%id" }, // глобальные опции
});

// store
export const useFiltersStore = defineStore("filters", () => {
  const filter = ref<Filter>("all");
  return { filter };
}, {
  persist: { storage: piniaPluginPersistedstate.localStorage(), pick: ["filter"] }, // ⚠️ имя опции pick
});
```

- В Nuxt-модуле **по умолчанию storage = cookies** (ключ = `$id` store): работает на сервере, значит без mismatch, но лимит cookie ~4 KB и они уходят с каждым запросом.
- `localStorage()`/`sessionStorage()` — только клиент: на сервере значения нет → возможен mismatch для того, что попадает в разметку.
- **Не храни** токены доступа и персональные данные в localStorage (XSS). Сессия — в httpOnly cookie на сервере.
- Persist только то, что действительно должно пережить перезагрузку (фильтры, настройки), а не серверные списки.

## Devtools

- Vue DevTools показывает вкладку Pinia: state каждого store, getters, timeline мутаций и actions (типы `direct`/`patch object`/`patch function`); можно редактировать state и делать time-travel по timeline ⚠️ (возможности зависят от версии DevTools).
- В Nuxt то же доступно через Nuxt DevTools ⚠️.
- HMR для stores в Vite-проекте без Nuxt: `if (import.meta.hot) import.meta.hot.accept(acceptHMRUpdate(useTodoStore, import.meta.hot))`. В Nuxt `acceptHMRUpdate` auto-import'ится.

## Тестирование: Vitest + `@pinia/testing`

**Unit-тест store** — свежий Pinia на каждый тест:

```ts
import { setActivePinia, createPinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

describe("todos store", () => {
  beforeEach(() => setActivePinia(createPinia()));

  it("filters open todos", () => {
    const store = useTodoStore();
    store.add("a"); store.add("b");
    store.toggle(store.todos[0].id);
    store.filter = "open";
    expect(store.visibleTodos.map(x => x.title)).toEqual(["b"]);
  });

  it("sets error status when load fails", async () => {
    vi.stubGlobal("$fetch", vi.fn().mockRejectedValue(new Error("500"))); // ⚠️ в Nuxt удобнее @nuxt/test-utils + registerEndpoint
    const store = useTodoStore();
    await expect(store.load()).rejects.toThrow("500");
    expect(store.status).toBe("error");
  });
});
```

Плагины store применяются только после установки Pinia в приложение — если store зависит от плагина, создай пустой app и `app.use(pinia)`.

**Компонентный тест** — `createTestingPinia`:

```ts
import { mount } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";

const wrapper = mount(TodoList, {
  global: {
    plugins: [createTestingPinia({
      createSpy: vi.fn,                       // обязателен, если Vitest без globals: true
      initialState: { todos: { todos: [{ id: 1, title: "x", done: false }], filter: "all" } },
      stubActions: ["load"],                  // true по умолчанию: все actions — заглушки
    })],
  },
});
const store = useTodoStore();
expect(store.load).toHaveBeenCalledTimes(1);
store.openCount = 5; // getters перезаписываемы только в тестах; undefined → вернуть исходный
```

- `stubActions: false` — реальный код + spy.
- Плагины передавай в `plugins: []` опций, а не через `testingPinia.use()`.
- Для типизированных моков Pinia docs предлагают helper `mockedStore`, оборачивающий actions в `Mock` Vitest.

.NET-аналогия: `createTestingPinia` — это `Moq` + in-memory DI-контейнер для теста; `setActivePinia(createPinia())` — новый `ServiceProvider` на тест (изоляция).

## Типизация с TypeScript

- Options store: тип state выводится из `state: () => ({...})`; для пустых массивов и union'ов приводи явно (`[] as Todo[]`, `"all" as Filter`) или опиши `interface TodoState` и `state: (): TodoState => ({...})`.
- Getter, использующий `this`, требует явного типа возвращаемого значения (ограничение вывода TS) ⚠️.
- Setup store типизируется как обычный Composition API: `ref<Todo[]>([])`.
- Тип store для параметров функций: `type TodoStore = ReturnType<typeof useTodoStore>`.
- Расширение типов плагина (`persist`, кастомные свойства) — через `declare module "pinia" { interface PiniaCustomProperties {...}; interface DefineStoreOptionsBase<S, Store> {...} }` ⚠️.
- DTO с сервера — отдельные типы (лучше генерировать из OpenAPI .NET-бэкенда, например через `openapi-typescript`/Kiota), store хранит уже UI-модель.

## Архитектура: store vs компонент vs server cache

Три вида состояния — три места:

| Вид | Примеры | Источник правды | Инструмент |
|---|---|---|---|
| **Local UI** | открыт ли modal, текст в input до submit | компонент | `ref` |
| **Shared client / workflow** | фильтры, выбранные строки, корзина до оформления, шаг wizard, текущий пользователь, feature flags | клиент | Pinia (или `useState` для мелочей), URL для shareable |
| **Server cache** | список задач, карточка товара, справочники | сервер | `useAsyncData`/`useFetch` (Nuxt), TanStack Query (`@tanstack/vue-query`) |

Server cache решает: дедупликацию запросов, кэш по ключу, stale-while-revalidate, refetch по фокусу/интервалу, инвалидацию после мутации, отмену, SSR-передачу через payload. Если ты переписываешь это в store руками — ты строишь свой плохой TanStack Query.

Рабочий паттерн для нашего примера:

```ts
// фильтр — Pinia (shared UI state, переживает переход между страницами)
const filters = useTodoFiltersStore();
const { filter } = storeToRefs(filters);

// данные — server cache с реактивным ключом
const { data: todos, status, error, refresh } = await useAsyncData(
  () => `todos-${filter.value}`,                      // реактивный key
  () => $fetch<Todo[]>("/api/todos", { query: { filter: filter.value } }),
);
```

> [!tip] 💡 Lead-угол
> На ревью задавай три вопроса к каждому новому полю store: *кто источник правды?* *должно ли оно пережить навигацию/перезагрузку?* *нужно ли его видеть в URL?* Если источник правды — сервер, полю не место в store. Зафиксируй это в ADR фронтенда: «серверные данные — `useAsyncData`/Vue Query; Pinia — UI/workflow/сессия». Это то же разделение, что read model vs domain state на бэкенде.

## Анти-паттерны

> [!warning] Частые ошибки
> - Деструктуризация store без `storeToRefs` → компонент «замёрз».
> - **God store** `useAppStore` на 1500 строк со всем подряд.
> - Копирование серверных данных в store «на всякий случай» + ручной кэш → рассинхрон с сервером и между stores.
> - Module-level `ref` или кэш в Nuxt → утечка данных между пользователями на сервере.
> - Несериализуемый state (классы, функции, инстансы SDK) → ошибка или потеря данных при гидрации.
> - `useStore()` на верхнем уровне модуля (вне setup/action) → «getActivePinia was called with no active Pinia» ⚠️ (точный текст ошибки) или чужой инстанс на сервере.
> - `$subscribe`/`watch` вместо getter для производных значений.
> - Подписки `detached: true` без отписки → утечки в SPA.
> - Setup store, не возвращающий часть state («приватное») → ломаются SSR, devtools, плагины.
> - Токены в persisted localStorage.
> - Бизнес-логика в компоненте, а store — просто «мешок полей», который меняют все кому не лень.
> - Циклические зависимости stores в теле setup.

## План практики

Тот же пример, что в [[MobX — обучающий гайд#План практики|гайде по MobX]]: **список задач с фильтрами и асинхронной загрузкой**. Делай в Nuxt 4 (TypeScript), чтобы сразу столкнуться с SSR. Бэкенд — Nuxt server route `server/api/todos.get.ts` с задержкой и случайной ошибкой или твой ASP.NET Core Minimal API.

### 1. Реактивность и store без UI

Создай options store `todos` (state/getters/actions) и напиши 3–4 теста Vitest с `setActivePinia(createPinia())`: add, toggle, фильтрация, `$reset`. Затем перепиши его в setup store и убедись, что тесты проходят без изменений. Научись отвечать: когда пересчитывается getter и почему не нужен `observer`, как в MobX?

### 2. Интеграция с компонентами

Экран: `TodoFilters.vue` меняет фильтр, `TodoList.vue` показывает `visibleTodos`, `TodoCounter.vue` — `openCount`. Используй `storeToRefs`. Специально сломай реактивность прямой деструктуризацией и посмотри в Vue DevTools на timeline мутаций (`direct` vs `patch object`).

### 3. Async state

Добавь `load()` со `status`/`error`, retry-кнопку, защиту от гонок и optimistic `toggle` с откатом. Подключи `$onAction` для логирования длительности и ошибок actions. Напиши тест на ветку ошибки.

### 4. SSR и границы store

Загрузи данные через `callOnce`, проверь в View Source, что задачи есть в HTML и в payload, а запрос на клиенте не повторяется. Затем **перенеси серверный список в `useAsyncData`** с реактивным ключом по фильтру, оставив в Pinia только фильтр. Сравни объём кода. Реши, где живёт ошибка, и как сбрасывать stores при logout (оркестрирующий action).

### 5. Persistence и подписки осознанно

Сохрани фильтр через `pinia-plugin-persistedstate`: сначала cookies (по умолчанию), затем localStorage — воспроизведи hydration mismatch и исправь его. Повтори с `useLocalStorage` + `skipHydrate`. Используй `$subscribe`/`watch` только для side effect (синхронизация в URL), не для вычислений.

### 6. Сравнение с MobX

Реализуй тот же store в React + MobX (шаги гайда по MobX) и заполни таблицу ниже своими словами: где отличаются отслеживание зависимостей, правила мутаций, жизненный цикл и SSR. Запиши 3 вывода для командного ADR.

## MobX ↔ Pinia

| Концепт | MobX | Pinia / Vue | .NET-аналогия |
|---|---|---|---|
| Состояние | `observable` (`makeAutoObservable`) | `state` / `ref` / `reactive` | свойства с `INotifyPropertyChanged` |
| Производное значение | `computed` (getter класса, кэшируется) | `getters` / `computed` (кэшируется) | вычисляемое свойство с инвалидацией (`Lazy<T>` со сбросом) |
| Изменение | `action` (с `enforceActions` — обязательно) | `actions`; прямое присваивание тоже разрешено | команда / метод сервиса |
| Async после `await` | `runInAction` / `flow` при strict-режиме | обычный `async/await` | `async` метод |
| Side effect на изменение | `reaction` / `autorun` / `when` | `$subscribe`, `watch`, `watchEffect` | обработчик `PropertyChanged`, `IObserver<T>` |
| Перехват операций | `spy`, `intercept`/`observe` | `$onAction` (`after`, `onError`) | middleware / MediatR `IPipelineBehavior` |
| Механизм реактивности | свой трекинг зависимостей при чтении в `observer`-рендере | Vue Proxy-реактивность, трекинг в `effect` рендера/`computed` | — |
| Подключение к UI | `observer(Component)` из `mobx-react-lite` — обязательно | не нужно: шаблон Vue уже реактивен | data binding WPF |
| Структура store | класс (OOP), часто несколько связанных через `RootStore` | функция `defineStore` с id; stores вызывают друг друга | сервисы в DI |
| Жизненный цикл | создаёшь сам (`new`, React Context) | глобальный реестр по id; SPA — singleton, Nuxt SSR — на запрос | singleton vs scoped |
| SSR | вручную (`enableStaticRendering`, свой store на запрос) ⚠️ | встроено в Nuxt: сериализация + гидрация | — |
| Devtools | mobx-devtools / spy ⚠️ | Vue DevTools: state, timeline, time-travel | — |
| Тесты | `new Store()` в тесте | `setActivePinia(createPinia())`, `@pinia/testing` | новый `ServiceProvider` / Moq |
| Где встречается | React-проекты (часто enterprise, OOP-стиль) | стандарт для Vue 3 / Nuxt | — |

**Главная разница в одной фразе:** MobX добавляет реактивность туда, где её нет (React), поэтому нужен `observer` и правила actions; Pinia организует реактивность, которая в Vue уже есть, поэтому её ценность — в структуре, devtools, SSR-гидрации и тестируемости.

**Когда что:** проект на Vue/Nuxt → Pinia (MobX не нужен). React-проект → MobX — один из вариантов наряду с Zustand/Redux Toolkit; серверные данные в обоих мирах — в TanStack Query.

## Готовность после курса

Можешь: написать типизированный options и setup store; объяснить state/getters/actions/`$patch`/`$subscribe`/`$onAction`; реализовать async loading/error без гонок; подключить Pinia в Nuxt с SSR и объяснить, почему store на сервере — на запрос; диагностировать hydration mismatch; выбрать между `ref`, `useState`, Pinia и `useAsyncData`; протестировать store и компонент с `@pinia/testing`; провести ревью фронтенд-PR по правилу «источник правды»; сравнить Pinia и MobX.

- [ ] Шаг 1 — store + unit-тесты
- [ ] Шаг 2 — компоненты + `storeToRefs` + DevTools
- [ ] Шаг 3 — async, гонки, optimistic, `$onAction`
- [ ] Шаг 4 — SSR, `callOnce` → `useAsyncData`
- [ ] Шаг 5 — persistence + `skipHydrate`
- [ ] Шаг 6 — сравнение с MobX + выводы для ADR

## Официальные материалы

- [Pinia — Introduction](https://pinia.vuejs.org/introduction.html)
- [Pinia — Defining a Store](https://pinia.vuejs.org/core-concepts/)
- [Pinia — State](https://pinia.vuejs.org/core-concepts/state.html) · [Getters](https://pinia.vuejs.org/core-concepts/getters.html) · [Actions](https://pinia.vuejs.org/core-concepts/actions.html)
- [Pinia — SSR](https://pinia.vuejs.org/ssr/) · [Nuxt](https://pinia.vuejs.org/ssr/nuxt.html)
- [Pinia — Composables в stores (`skipHydrate`)](https://pinia.vuejs.org/cookbook/composables.html)
- [Pinia — Testing](https://pinia.vuejs.org/cookbook/testing.html)
- [Nuxt — State Management (`useState`)](https://nuxt.com/docs/4.x/getting-started/state-management)
- [Nuxt — Data Fetching](https://nuxt.com/docs/4.x/getting-started/data-fetching) · [`callOnce`](https://nuxt.com/docs/4.x/api/utils/call-once)
- [pinia-plugin-persistedstate — Nuxt](https://prazdevs.github.io/pinia-plugin-persistedstate/frameworks/nuxt)
- [TanStack Query for Vue](https://tanstack.com/query/latest/docs/framework/vue/overview)
