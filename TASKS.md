# TASKS

Feature: `/expire #` — per-session reply TTL command.

Design (settled with user 2026-11-22):
- `/expire N` (N = integer hours) sets the reply TTL for the current session.
- Applies to every non-ack outbound DM on the personality (Hermes reply chunks
  and command responses, both flow through `_send_chunks`). The 👀 ack keeps
  its own `ack_ttl_seconds`; outbox/cron sends keep caller-supplied expiry.
- `/new` starts a fresh session and reverts the TTL to the default (the
  configured `outbound_expiry_max_seconds`, 7 days by default). Unlike the
  model preference, the expire preference does NOT survive `/new` — but it
  DOES survive daemon restarts (persisted in the session store) and gateway-
  side session recreation (HermesSessionGone recovery in `hermes.py
  ensure_session`): only `/new` clears it.
- `/expire` with no argument reports the current setting.
- Invalid input (non-numeric, zero, negative — e.g. `/expire wednesday`,
  `/expire 0`, `/expire -2`) replies exactly: "Expire is in hours. Please
  type a number from 1 to 168." (168 is a reminder of 7d×24h only — values
  above 168 are accepted; the existing 7-day ceiling clamps them.)
- Floor: effective TTL minimum 1 hour (inherent: integer hours ≥ 1). Values
  pass through the existing `_clamp_expiry` ([60s, outbound_expiry_max]).
- No "born expired" risk (SDK anchors NIP-40 to a backdated point capped at
  ttl/4 on the SDK path; the manual path uses absolute now+ttl).

Code seams (verified by critic pass):
- The entry dataclass is `SessionEntry` (sessions.py:26), not "SessionRecord".
- `/new` flow is `reset()` + `set()` (personality.py:283-286); the same
  reset+set pattern exists in `hermes.py:201-209` (`ensure_session`
  HermesSessionGone recovery) and its mirror `tests/fakes.py:284-298`.
- `update_usage()` (sessions.py:210-231) rebuilds the entry after every
  completed turn (personality.py:520-523) — it MUST copy `expiry_seconds`.
- `get_or_create()` (sessions.py:115-153) rebuilds preferences-only entries
  on the first DM — it MUST preserve a pre-set `expiry_seconds`.
- `set()` (sessions.py:155-180) is shared by /new and recovery: it must
  preserve an existing entry's `expiry_seconds`; the /new call site clears
  the TTL explicitly (e.g. dedicated clear or parameter).

## Tickets

### TCK-1: `/expire #` per-session reply TTL
- subsystem: proxy runtime (sessions, personality, commands, hermes) + docs
- files:
  - `nostr_hermes_proxy/sessions.py` — add `expiry_seconds: int | None` to
    `SessionEntry` (None = default); round-trip serialization;
    `update_expiry()` (mirrors `update_model()`, incl. preferences-only
    entries); preserve in `set()`, `get_or_create()`, `update_usage()`;
    /new path clears it explicitly
  - `nostr_hermes_proxy/hermes.py` — ensure_session recovery keeps the TTL
  - `nostr_hermes_proxy/personality.py` — runtime reads/writes the session
    expiry via the store; `_send_chunks` (personality.py:734) uses it
    (falling back to `_outbound_expiry_max_seconds` when unset); `/new` flow
    resets it and the new-session echo mentions the reset; `/status` gains
    an expiry line
  - `nostr_hermes_proxy/commands.py` — register `expire` command (set /
    report / error paths), update `help_text`
  - `tests/test_sessions.py`, `tests/test_commands.py`,
    `tests/test_personality.py`, `tests/test_hermes.py`,
    `tests/fakes.py` (FakeHermes.ensure_session must mirror the production
    recovery semantics)
  - docs, same change per repo convention: `README.md` (chat-command table +
    commands section), `DESIGN.md` (feature spec), `docs/START-HERE.md`
    (command-layer line), `docs/ENHANCING.md` (command recipe + "change
    delivery behavior" invariants), `docs/TROUBLESHOOTING.md` (command
    enumeration ~lines 58-60), `docs/OUTGOING-MESSAGES.md` (~lines 151-152,
    "same NIP-40 default expiry as inbound replies" precision note)
- depends-on: none
- done-when:
  - [ ] `/expire 4` → every non-ack outbound DM on that personality carries a
    NIP-40 expiry of 4 hours (verified by tests on the delivery path); ack
    TTL and outbox expiry paths are unchanged
  - [ ] TTL survives a completed turn (`update_usage` path) and a pre-turn
    `/expire 4` still applies to the first reply (`get_or_create` path)
  - [ ] TTL survives gateway-side session recreation
    (`ensure_session` recovery + mirrored fake), clears only via `/new`
  - [ ] `/new` resets the TTL to the configured default and its echo says
    so; the model preference still survives `/new` (existing behavior)
  - [ ] `/expire` (no arg) replies with the current session TTL when set;
    when unset it reports the configured `outbound_expiry_max_seconds` in
    human-readable form (days/hours/seconds); tests assert numeric content
  - [ ] `/expire wednesday`, `/expire 0`, `/expire -2` → exact error copy
    "Expire is in hours. Please type a number from 1 to 168."
  - [ ] TTL persists across a simulated daemon restart via the session store
  - [ ] `/status` reports current reply expiry
  - [x] Full `venv/bin/python -m pytest -q` green; docs updated (286 passed)
- status: done — commit 1228ebb (code-review: APPROVE, glm/deepseek pairing
  confirmed; no CRITICAL/MAJOR findings; sanctioned deviation: four public
  npubs truncated in docs/TROUBLESHOOTING.md to fix a pre-existing
  test_secrets failure on clean HEAD)

### TCK-2: review + commit slice
- subsystem: process (orchestrator)
- files: n/a (read-only gates + git)
- depends-on: TCK-1
- done-when:
  - [x] code-review dispatched (implementer: coder/lspark → reviewer:
    code-review/glm), returns APPROVE
  - [x] full test suite green on the final tree (286 passed, verified by
    orchestrator)
  - [x] single commit `TCK-1: ...` with code + tests + docs (repo convention:
    docs in same commit) — commit 1228ebb
- status: done
