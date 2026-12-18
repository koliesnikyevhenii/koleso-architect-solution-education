---
tags: [nuxt, tailwind, design-system, learning]
module: 9
---

# 09. Forms and Validation — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[09 - Theory|Theory]] · [[09 - Under the Hood|Under the Hood]] · [[09 - Hands-on Lab|Hands-on Lab]] · [[09 - Production Best Practices|Production Best Practices]] · [[09 - Common Mistakes|Common Mistakes]] · [[09 - Interview Questions|Interview Questions]] · [[09 - Resources|Resources]] · [[09 - Checklist|Checklist]]

---

## Задание

1. pnpm add zod; добавь shadcn input/label/button.
2. Сделай edit device form для name и reportingIntervalSec.
3. В Mock API создай PATCH endpoint с собственной server validation через shared schema.
4. Вызови request из submit handler, сохрани ввод после 500, покажи server field errors и success.
5. Симулируй invalid input, offline, double-click, 409 conflict. Обнови таблицу после успеха.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```ts
// shared/schemas/device.ts
import { z } from 'zod'
export const deviceEdit = z.object({
  name: z.string().trim().min(1).max(64),
  reportingIntervalSec: z.number().int().min(1).max(3600),
})
export type DeviceEdit = z.infer<typeof deviceEdit>

// В setup компонента формы:
const form = reactive({ name: '', reportingIntervalSec: 10 })
const errors = ref<Record<string, string[] | undefined>>({})
const pending = ref(false)
async function submit() {
  if (pending.value) return
  const parsed = deviceEdit.safeParse(form)
  if (!parsed.success) {
    errors.value = parsed.error.flatten().fieldErrors
    return
  }
  pending.value = true
  try {
    await $fetch('/api/devices/rover-01', { method: 'PATCH', body: parsed.data })
    await refreshNuxtData('devices')
  } catch (e) {
    // Map ValidationProblemDetails and expose global failure; keep form data.
    console.error('Save failed', e)
  } finally { pending.value = false }
}
```

## Приёмка

- Некорректные данные не отправляются или отклоняются сервером.
- Ошибки читаемы и связаны с fields.
- Успешное сохранение обновляет UI; ввод не потерян при failure.
