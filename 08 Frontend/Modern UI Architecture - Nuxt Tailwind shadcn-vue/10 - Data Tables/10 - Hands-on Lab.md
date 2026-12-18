---
tags: [nuxt, tailwind, design-system, learning]
module: 10
---

# 10. Data Tables — Hands-on Lab

[[00 - Dashboard|Dashboard]] · [[Nuxt-Tailwind-Setup|Setup]] · [[Robotics-Project-Blueprint|Project blueprint]]

[[10 - Theory|Theory]] · [[10 - Under the Hood|Under the Hood]] · [[10 - Hands-on Lab|Hands-on Lab]] · [[10 - Production Best Practices|Production Best Practices]] · [[10 - Common Mistakes|Common Mistakes]] · [[10 - Interview Questions|Interview Questions]] · [[10 - Resources|Resources]] · [[10 - Checklist|Checklist]]

---

## Задание

1. pnpm add @tanstack/vue-table, добавь table из registry.
2. Сгенерируй 100 mock devices с id/name/status/battery; сделай columns.
3. Реализуй sorting, filter by name/status и pagination. Добавь loading/error/empty.
4. Переведи на server pagination (stretch); передавай query parameters и проверяй диапазоны на server.
5. Добавь accessible sorting button и aria-sort; проверь сохранение filter state в URL.

## Стартовый фрагмент

> [!info] Это учебный фрагмент, который надо адаптировать к своему app, а не готовый отдельный executable проект.

```ts
import { useVueTable, getCoreRowModel, getSortedRowModel,
  getFilteredRowModel, getPaginationRowModel, type ColumnDef } from '@tanstack/vue-table'
type Device = { id: string; name: string; battery: number }
const devices = ref<Device[]>([])
const columns: ColumnDef<Device>[] = [
  { accessorKey: 'name', header: 'Device' },
  { accessorKey: 'battery', header: 'Battery (%)' }
]
const table = useVueTable({
  get data() { return devices.value },
  columns,
  getRowId: row => row.id,
  getCoreRowModel: getCoreRowModel(),
  getSortedRowModel: getSortedRowModel(),
  getFilteredRowModel: getFilteredRowModel(),
  getPaginationRowModel: getPaginationRowModel(),
})
// В template: getHeaderGroups(), getRowModel().rows, FlexRender для cells.
```

## Приёмка

- Таблица сортируется и фильтруется корректно.
- Pagination не теряет stable id и не путает данные.
- Loading/error/empty различимы.
