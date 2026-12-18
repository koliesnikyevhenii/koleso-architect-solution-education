# MobX — обучающий гайд

> [!tip] Парный гайд для Vue/Nuxt: [[Pinia — обучающий гайд]]

> [!summary] Коротко
> MobX — библиотека управления состоянием JavaScript/TypeScript, основанная на наблюдаемом состоянии и автоматическом отслеживании зависимостей. Когда observable-данные меняются, вычисляемые значения обновляются, а подписанные React-компоненты перерисовываются.

## Сначала уточним контекст

MobX — не сервер и не база данных, а управление состоянием в клиентском приложении. В React он часто используется вместе с `mobx-react-lite`. Если твой проект на Vue, у Vue уже есть своя реактивная модель и MobX обычно не нужен. Поэтому изучай MobX как отдельную модель состояния и сравнивай её с тем, что уже знаешь в Vue/Pinia, а не как обязательную добавку к каждому фронтенду.

## Четыре ключевых понятия

| Понятие | Что означает |
|---|---|
| Observable | Состояние, за которым MobX наблюдает |
| Action | Функция, изменяющая состояние |
| Computed | Производное значение, кэшируемое пока его зависимости не меняются |
| Reaction | Эффект/реакция на изменения, например синхронизация или побочное действие |

Короткая формула: **state меняется → производные значения пересчитываются → observers обновляются**.

## Небольшой store

```ts
import { makeAutoObservable } from "mobx";

type Todo = { id: number; title: string; done: boolean };

class TodoStore {
  todos: Todo[] = [];
  filter: "all" | "open" | "done" = "all";

  constructor() {
    makeAutoObservable(this);
  }

  get visibleTodos() {
    if (this.filter === "open") return this.todos.filter(x => !x.done);
    if (this.filter === "done") return this.todos.filter(x => x.done);
    return this.todos;
  }

  add(title: string) {
    this.todos.push({ id: Date.now(), title, done: false });
  }

  toggle(id: number) {
    const todo = this.todos.find(x => x.id === id);
    if (todo) todo.done = !todo.done;
  }
}
```

В React компонент читает store внутри `observer(...)`. Если компонент прочитал `visibleTodos`, MobX отслеживает использованные observable значения и обновляет компонент при их изменении.

## План практики

### 1. Реактивность без React

Пройди 10-minute introduction. Создай обычный store и посмотри, как observable/action/computed/reaction работают отдельно от UI. Научись отвечать: кто отслеживает изменение и когда computed пересчитывается?

### 2. React integration

Сделай маленький React + TypeScript экран списка задач. Store должен содержать список, фильтр, loading/error и метод загрузки. Один компонент наблюдает список, другой меняет фильтр. Проверь, что компонент обёрнут в `observer` и данные читаются во время рендера.

### 3. Async state

Добавь загрузку с API, состояния `loading/error/success`, повтор запроса. Изменения до/после `await` должны быть понятны MobX; соблюдай выбранный `enforceActions` режим и актуальные правила MobX 6.

### 4. Границы store

Раздели состояние UI (фильтр, открытая панель) и серверные данные. Не дублируй без причины одно и то же состояние между MobX, URL, компонентом и query-кэшем. Реши, где должны жить ошибки и как сбрасывать store при смене пользователя.

### 5. Reactions осознанно

Используй reaction/autorun для конкретных side effects, например сохранить пользовательскую настройку. Не применяй reaction для вычисляемых значений, которые можно выразить computed, и не создавай реакции без disposer/жизненного цикла.

### 6. Сравнение с Vue

Сопоставь observable/computed/reaction с Vue `reactive`/`computed`/`watch`. Запиши, что похоже и где различаются правила интеграции, наблюдения и жизненного цикла. Это поможет быстро понять MobX через знакомую реактивность, но не смешивать API двух фреймворков.

## Частые ошибки

> [!warning] Не всё надо превращать в observable
> Явно определяй, какое состояние действительно должно быть общим и реактивным. Избыточное глобальное состояние усложняет жизненный цикл и тестирование.

- Компонент не обновляется, потому что не wrapped в `observer` или observable прочитан вне наблюдаемого рендера.
- Reaction используется вместо computed и создаёт лишние побочные эффекты.
- Store становится контейнером для всей логики приложения без границ ответственности.
- Асинхронное изменение состояния не учитывает actions/enforcement.
- Один и тот же серверный объект копируется в несколько независимых stores.
- Store смешивает состояние авторизации, UI и бизнес-данные без необходимости.

## Готовность после курса

Можешь написать типизированный store, объяснить observable/action/computed/reaction, подключить его к React через observer, реализовать async loading/error и сравнить MobX-реактивность с Vue.

## Официальные материалы

- [MobX getting started](https://mobx.js.org/getting-started)
- [The gist of MobX](https://mobx.js.org/the-gist-of-mobx.html)
- [MobX API](https://mobx.js.org/api.html)
- [MobX React integration](https://mobx.js.org/react-integration.html)
- [MobX configuration](https://mobx.js.org/configuration.html)
