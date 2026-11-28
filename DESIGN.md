# Design — AI Quota Web

<!-- impeccable:design-schema 1 -->

## World

Field Console UI (pinned): near-black Operate console, Space Grotesk display numerals, JetBrains Mono for chrome/data, thin separators, tabular numbers, accent `#b4c96d`.

## Surface

Single loopback page: status strip (brand + active emails + refresh) → account grid. Each account is a button; active = accent inset border + ●. Click switches account. Empty state teaches “login Cursor/Codex”.

## Tokens

Imported from `web/vendor/field-console/field-console.css`; app overrides deepen the page background in `web/styles.css`.

## Motion

160ms border/shadow on cards; disabled under `prefers-reduced-motion`.
