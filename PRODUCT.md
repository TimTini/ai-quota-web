# AI Quota Web

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

delegated: Python FastAPI + static Field Console HTML/CSS/JS (local loopback tool; no SPA framework needed).

## Users

The operator at their Windows desk, already using Cursor and ChatGPT/Codex, who needs to check remaining quota and switch nick by email several times a day.

## Product Purpose

Show Cursor and ChatGPT quota per email, auto-sync auth when login changes, and switch the live account on click. Success: open the page, see used %, click another email, Cursor/Codex is on that nick.

## Positioning

Email-keyed auto discovery and update of local AI auth — no manual token paste for day-to-day use.

## Operating Context

Windows desktop; Cursor `state.vscdb`; Codex `~/.codex/auth.json`; loopback browser tab beside the IDE.

## Capabilities and Constraints

- Auto-add / update accounts by email when Cursor or Codex auth changes.
- ChatGPT keys by **email + workspace** (`chatgpt_account_id`); UI shows workspace title / plan.
- Poll and display quota; click card to switch Cursor (and ChatGPT when a stored snapshot exists).
- Bind `127.0.0.1:8767` only; tokens in gitignored `data/`.
- Quota + switch only (no sensors / PC metrics).

## Brand Commitments

Visual world pinned to **Field Console UI** (dark console tokens, Space Grotesk + JetBrains Mono).

## Evidence on Hand

Prior working quota APIs and auth helpers in sibling repo `ai-quota-bridge`; Field Console assets from its mockup.

## Product Principles

1. Email is the identity key.
2. Auth changes update the store without asking.
3. The page is an Operate surface: scan, click, done.
4. Secrets never leave the machine or the gitignore.

## Accessibility & Inclusion

Keyboard-operable account cards, visible focus, contrast from Field Console tokens, respect `prefers-reduced-motion`.
