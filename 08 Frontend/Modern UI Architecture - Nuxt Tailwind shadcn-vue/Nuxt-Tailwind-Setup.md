---
tags: [nuxt, tailwind, design-system, learning]
---

# Nuxt / Tailwind / shadcn-vue — Setup

## Перед стартом

Используй поддерживаемую Node LTS, pnpm и Git. Целевые major: Nuxt 4, Vue 3, Tailwind 4. Прежде чем устанавливать зависимости, проверь npm metadata:

```bash
node --version
pnpm --version
pnpm view nuxt@4 engines
pnpm view shadcn-vue@latest version
pnpm view @tailwindcss/vite@4 peerDependencies
pnpm view shadcn-nuxt@latest peerDependencies
```

Если CLI latest предлагает будущий major Nuxt, выбирай Nuxt 4 шаблон/версию. Зафиксируй package.json, pnpm-lock.yaml и Node version. Не игнорируй peer dependency errors.

## 1. Проект и Tailwind

```bash
pnpm create nuxt@latest robotics-control-center
cd robotics-control-center
# Убедись, что Nuxt имеет major 4.
pnpm add -D tailwindcss@4 @tailwindcss/vite@4 typescript
mkdir -p app/assets/css
```

В `app/assets/css/tailwind.css`:

```css
@import "tailwindcss";
```

В `nuxt.config.ts` добавь Vite plugin и CSS entry; совмести с существующими настройками, не теряя стили и модули.

```ts
import tailwindcss from '@tailwindcss/vite'

export default defineNuxtConfig({
  css: ['~/assets/css/tailwind.css'],
  vite: { plugins: [tailwindcss()] }
})
```

Используем один способ подключения Tailwind: Vite plugin, не добавляй одновременно @nuxtjs/tailwindcss. В `app/app.vue`:

```vue
<template>
  <NuxtLayout><NuxtPage /></NuxtLayout>
</template>
```

В `app/pages/index.vue` создай заголовок с utility classes. Запусти pnpm dev, проверь CSS в DevTools.

## 2. shadcn-vue init

Сделай init до модуля Design Tokens, чтобы с самого начала работать с одним CSS-файлом.

```bash
pnpm dlx nuxi@latest module add shadcn-nuxt
pnpm dlx nuxi prepare
pnpm dlx shadcn-vue@latest init
pnpm dlx shadcn-vue@latest add button
```

Сверь сгенерированный `nuxt.config.ts` (shadcn module один раз) и `components.json`. Для имен без Ui prefix настрой shadcn; component dir должен указывать на app/components/ui через alias @.

```ts
// Добавить к ранее созданному Nuxt config:
modules: ['shadcn-nuxt'],
shadcn: {
  prefix: '',
  componentDir: '@/components/ui'
}
```

Проверь, что CLI использует app/assets/css/tailwind.css, aliases для ui/utils соответствуют app structure, а sources лежат внутри app. Если Nuxt auto-import конфликтует, импортируй конкретный компонент явно. Не затирай CSS, который сгенерировал init.

```vue
<template>
  <Button>Smoke test</Button>
</template>
```

Последующие зависимости добавляй по мере прохождения Labs. Для reproducibility после получения рабочей конфигурации зафиксируй версии и lockfile. CLI @latest в примерах — bootstrap, не требование автоматически обновлять уже рабочий проект.

## 3. Build baseline

```bash
pnpm dev
pnpm build
pnpm exec nuxt typecheck
git add .
git commit -m "Initialize Nuxt UI learning project"
```

Если typecheck потребует vue-tsc, установи совместимую dev dependency согласно Nuxt docs. Проверь build log; не отключай проверку типов ради успешной сборки.

## 4. Тестирование (модуль 13)

Для простых Vue компонентов можно использовать отдельный `vitest.config.ts` с vue plugin и happy-dom; для Nuxt runtime компонентов выбери официальный Nuxt test-utils config. Установи @vitejs/plugin-vue совместимой версии при необходимости. Пример минимального Playwright config:

```ts
import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: './tests/e2e',
  use: { baseURL: 'http://localhost:3000' },
  webServer: {
    command: 'pnpm dev --port 3000',
    url: 'http://localhost:3000',
    reuseExistingServer: !process.env.CI
  }
})
```

```bash
pnpm exec playwright install chromium
pnpm exec playwright test
```

## Документация

- https://www.shadcn-vue.com/docs/installation/nuxt
- https://tailwindcss.com/docs/installation/using-vite
- https://nuxt.com/docs/4.x/getting-started/installation
- https://nuxt.com/docs/4.x/getting-started/testing

Переход: [[01 - Theory]] · [[00 - Dashboard]]
