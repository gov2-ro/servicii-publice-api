---
name: platform
description: Check, add and profile a public digital platform (portal or e-service) by URL. Use when the owner types /platform <url>.
---

# /platform <url>

Register and profile one platform. The argument is a URL or a host.
Work in the repository root. Use `uv run scripts/platforms.py`.

1. Run `uv run scripts/platforms.py check <url>`. Read the output: known or new, CNSP services, related hosts.
2. If the host is new, run `uv run scripts/platforms.py add <url> [--name ...] [--institution-id N] [--note ...]`.
   Use `--name` only when the name is clear. Do not invent an institution.
3. Run `uv run scripts/platforms.py profile <host>`. This calls Periplus in polite mode, with no network bypass.
   Periplus reads its contact from its own `periplus.toml`. Never copy or print that contact.
4. If `profile` fails, stop and report the error. Do not use `--impersonate`. Do not change the Periplus repository.
5. Read `data/platforms/<host>.json`. Write a summary of 5 lines:
   - Known or new (and source: `cnsp` or `manual`).
   - Status class (`profile_status`).
   - Robots rules (`site_rules.summary`, `robots.*` signals): what the site forbids.
   - Technology (`tech.*` signals): CMS, CDN, challenge.
   - CNSP services that link to the host: the count and up to 3 names.

Rules: one host for each run. Do not profile with `--all-unprofiled` unless the owner asks.
