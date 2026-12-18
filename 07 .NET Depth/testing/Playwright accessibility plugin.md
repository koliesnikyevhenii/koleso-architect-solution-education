# Accessibility Testing in Playwright — @axe-core/playwright

## What is it

`@axe-core/playwright` is the official integration of **axe-core** (Deque's accessibility engine) for Playwright. It scans a rendered page in a real browser and reports violations of accessibility rules, mapped to **WCAG** standards.

> [!info] The pieces
> - **axe-core** — the rules engine that does the actual analysis (used by Lighthouse, the axe DevTools browser extension, etc.)
> - **@axe-core/playwright** — a thin wrapper (`AxeBuilder`) that injects axe-core into the page Playwright controls and returns the results
> - **WCAG** — Web Content Accessibility Guidelines, the standard axe rules are mapped to (levels A, AA, AAA)

> [!warning] Automated checks are not full coverage
> axe-core reliably catches roughly **30–40%** of WCAG issues — the ones a machine can detect (missing alt text, low contrast, missing labels, bad ARIA, heading order). The rest (keyboard traps, focus order that *makes sense*, meaningful alt text, screen-reader experience) still needs manual testing. Automated a11y testing is a **floor, not a ceiling**.

---

## Setup

```bash
npm install --save-dev @axe-core/playwright @playwright/test
```

`@axe-core/playwright` ships axe-core as a dependency, so you don't install it separately.

---

## Basic usage

```ts
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test('home page has no automatically detectable a11y violations', async ({ page }) => {
  await page.goto('https://example.com');

  const results = await new AxeBuilder({ page }).analyze();

  expect(results.violations).toEqual([]);
});
```

`AxeBuilder` takes the `page` (it needs a live, rendered page), and `.analyze()` runs the scan against the **current DOM state**. So scan *after* the UI is in the state you want to test (modal open, list loaded, etc.).

---

## Scoping the scan

### Limit to part of the page — `.include()` / `.exclude()`

Useful when you only own one component, or want to skip third-party widgets you can't fix.

```ts
const results = await new AxeBuilder({ page })
  .include('#main-content')          // only scan this
  .exclude('#third-party-ad')        // ignore this
  .exclude('.cookie-banner')
  .analyze();
```

### Limit to specific WCAG levels — `.withTags()`

The most common configuration. Tags select which rule set runs.

```ts
const results = await new AxeBuilder({ page })
  .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
  .analyze();
```

> [!info] Common tags
> - `wcag2a`, `wcag2aa`, `wcag2aaa` — WCAG 2.0 levels
> - `wcag21a`, `wcag21aa` — WCAG 2.1 additions
> - `wcag22aa` — WCAG 2.2
> - `best-practice` — Deque recommendations beyond WCAG
> - `section508` — US Section 508

### Run or disable specific rules

```ts
// Only these rules
const results = await new AxeBuilder({ page })
  .withRules(['color-contrast', 'image-alt'])
  .analyze();

// All rules except these (e.g. a known false positive)
const results = await new AxeBuilder({ page })
  .disableRules(['color-contrast'])
  .analyze();
```

---

## Reading the results

`analyze()` returns an object with four arrays. The one you assert on is usually `violations`.

```ts
const results = await new AxeBuilder({ page }).analyze();

results.violations;   // failed rules  ← assert this is empty
results.passes;       // rules that passed
results.incomplete;   // needs a human to confirm (axe wasn't sure)
results.inapplicable; // rules with no matching elements on the page
```

Each violation is detailed enough to debug from:

```ts
for (const v of results.violations) {
  console.log(v.id);          // 'color-contrast'
  console.log(v.impact);      // 'minor' | 'moderate' | 'serious' | 'critical'
  console.log(v.help);        // short human description
  console.log(v.helpUrl);     // link to Deque docs explaining the fix
  console.log(v.nodes);       // every element that failed, with CSS selector + HTML snippet
}
```

---

## Reusable fixture (recommended)

Don't repeat `withTags(...)` in every test. Wrap `AxeBuilder` in a Playwright fixture so the config lives in one place.

```ts
// axe-test.ts
import { test as base } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

type AxeFixture = {
  makeAxeBuilder: () => AxeBuilder;
};

export const test = base.extend<AxeFixture>({
  makeAxeBuilder: async ({ page }, use) => {
    const makeAxeBuilder = () =>
      new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
        .exclude('#commonly-reused-third-party-widget');

    await use(makeAxeBuilder);
  },
});

export { expect } from '@playwright/test';
```

```ts
// some.spec.ts
import { test, expect } from './axe-test';

test('navigation menu is accessible', async ({ page, makeAxeBuilder }) => {
  await page.goto('/');
  const results = await makeAxeBuilder().analyze();
  expect(results.violations).toEqual([]);
});
```

---

## Attaching results to the HTML report

When a test fails, attach the full violations JSON so you (or CI) can see exactly what broke without re-running.

```ts
test('a11y with report attachment', async ({ page }, testInfo) => {
  await page.goto('/');
  const results = await new AxeBuilder({ page }).analyze();

  await testInfo.attach('accessibility-scan-results', {
    body: JSON.stringify(results, null, 2),
    contentType: 'application/json',
  });

  expect(results.violations).toEqual([]);
});
```

---

## Testing dynamic states

axe scans the DOM as it is *right now*. To cover a component's states, drive the UI first, then scan.

```ts
test('modal dialog is accessible when open', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Open settings' }).click();
  await expect(page.getByRole('dialog')).toBeVisible();

  // scan only the dialog, only after it's open
  const results = await new AxeBuilder({ page })
    .include('[role="dialog"]')
    .analyze();

  expect(results.violations).toEqual([]);
});
```

---

## Handling existing violations (legacy apps)

A brownfield app will have hundreds of violations on day one. Failing the build immediately is impractical. Two common strategies:

1. **Per-rule baseline** — disable the noisiest rules, fix them over time, then re-enable.
2. **Fingerprint snapshot** — record the *current* set of violation IDs and only fail on **new** ones.

```ts
// Only fail on violation rule IDs we haven't already acknowledged
const KNOWN = new Set(['color-contrast', 'landmark-one-main']);

const results = await new AxeBuilder({ page }).analyze();
const newViolations = results.violations.filter(v => !KNOWN.has(v.id));

expect(newViolations).toEqual([]);
```

---

## Bonus: Playwright's built-in accessibility — not the same thing

Playwright has a built-in `page.accessibility.snapshot()` that dumps the **accessibility tree** (what a screen reader would expose). It is **not** a rule checker — it doesn't find WCAG violations. Use it to assert that an element exposes the right role/name, not for compliance scanning.

```ts
const snapshot = await page.accessibility.snapshot();
// snapshot is the a11y tree; inspect roles/names, not violations
```

> [!tip]
> For "does this element have the right accessible name/role", prefer Playwright's **role locators** — `page.getByRole('button', { name: 'Submit' })`. If the locator finds it, the accessible name is correct. This bakes a11y assertions into your normal functional tests for free.

---

## Best practices

- **Scan after rendering / interaction**, not before — axe sees only the current DOM.
- **Pin your WCAG tags** (`wcag2aa` + `wcag21aa` is a sensible default) instead of running every rule.
- **Use role locators everywhere** in functional tests — accessible queries double as a11y checks.
- **Attach results** to the report so CI failures are debuggable.
- **Treat it as a floor.** Pair automated scans with keyboard-only and screen-reader manual passes.
- **Read `incomplete`**, not just `violations` — those are real issues axe couldn't auto-confirm.

---

## Related

- [[xUnit — Unit Testing]]
