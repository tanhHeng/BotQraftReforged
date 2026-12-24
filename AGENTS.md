# Working on BotQraftReforged

Keep plans and specifications in a local-only directory (such as the ignored `reference/` tree) or in session storage. Never commit them or require them in a fresh checkout.

BotQraft is a standalone Python framework for official QQ bots in groups and C2C chats. It reuses MCDReforged (MCDR) plugin and command code without running an MCDR host.

## Find the contract

- Start with the affected caller, implementation and tests. [Architecture](docs/botqraft-dev/architecture.md) maps the packages and startup sequence. [Conventions](docs/botqraft-dev/conventions.md) covers Python and documentation style.
- `botqraft/api/` defines the public plugin surface through its exports. Check `docs/plugin-dev/` for plugin contracts, `docs/api-reference/` for signatures and fields (checked by `tests/test_api_reference.py`) and `docs/quick-start/` for operator behavior. Flag discrepancies before changing a public contract. Update affected callers, examples and docs together. For an approved rename, migrate all uses without leaving aliases.
- For QQ behavior, consult the [official documentation](https://bot.q.qq.com/wiki/). Cite the original page URL. Record observed differences and their evidence in the relevant tracked docs. Local `qq_docs/` exports and `reference/` notes are optional, not build inputs.
- `tests/` contains pytest regressions and a local QQ harness. `test/` is an ignored live instance, not the test suite. Keep credentials, logs, instance data and exported QQ documents out of commits.
- `example_plugins/` demonstrates public imports. When changing GPL-3.0-only `qq_jrrp`, append dated modification notes to the affected module docstrings and `NOTICE`. Preserve previous notices.

## Backend rules

### Validate at the boundary

Before adding a guard, identify the input or state transition that can violate the assumption, who owns the check and what the caller should observe. If an earlier step already guarantees the condition, use that guarantee. Check again only when the data or its owner can change.

- Validate plugin arguments, configuration, files and QQ responses where they enter the relevant subsystem. Normalize an ID, route or enum once. Use the resulting type internally rather than repeatedly probing attributes or accepting speculative input shapes.
- Keep checks that protect different representations or times. Validate supplied configuration before MCDR repairs missing fields and the merged result afterward. Mutable keyboard data can change before encoding; passive replies can expire during upload.
- Use `Runtime.is_ready()` for overall readiness. A second gateway check does not make submission atomic. Handle rejection at the actual submission boundary.
- Distinguish identity from routing. `User.id` identifies a user; group and C2C OpenIDs address conversations. Require a verified private route for a C2C grant, not for an unrelated group or global grant. Enforce command permissions server-side, independently of button visibility.
- A logical storage update should have one commit point. Validate first, persist once and keep memory consistent with disk on failure. A lock alone does not make two writes atomic.

### Own work and failures

- The network thread owns HTTP and the gateway. The synchronous executor serializes commands, most callbacks and plugin lifecycle work. The async executor runs plugin coroutines. Keep blocking I/O off event loops. Never wait on the executor running the current callback; request shutdown with `server.exit()`.
- Each task needs one owner for completion, cancellation and diagnostics. Reuse `observe_future`, `complete_future` and `report_error` where applicable. Preserve the operation name, the caller's result and useful error evidence. Avoid attaching another observer to an already observed Future.
- Catch exceptions where code can recover, translate a boundary error or release resources. Let unexpected failures surface. Preserve cancellation and distinguish a definitely unsent request from `ResultUnknownError`. Never automatically replay a message or interaction that QQ may have accepted.
- Give each acquired resource a cleanup path, including partial startup. Signal startup failure to waiting threads. Bound shutdown waits and release completed tasks. Keep independent state only when it has independent transitions.
- Route sends through `MessageSender`. Validate and snapshot mutable inputs before handing work to the network loop. Keep `send` distinct from passive replies. Use `MessageSender.PASSIVE_LIFETIME` for scene-specific deadlines. Reconnecting the gateway must not dispatch a second startup event.
- Keep secrets out of logs, exceptions, fixtures and examples. Cover structured and malformed responses, authentication headers, session IDs and signed URLs. Redact diagnostic copies without changing protocol data.

### Write Python for this repository

- Support Python 3.11 and newer. Check `requirements.txt` for the supported MCDR range. Isolate native adaptations in the existing adapters; never patch MCDR globals. Keep the package version in `botqraft/constants/core_constant.py` and preserve `botqraft/py.typed`.
- Annotate public signatures, including `-> None`, and ambiguous long-lived state. Use `self: Self` from `typing_extensions`. Use `from __future__ import annotations` when needed and `TYPE_CHECKING` for type-only imports. Keep types available at runtime when serializers inspect them.
- Prefer precise return types and the least restrictive input type the implementation needs. Narrow dynamic data at the boundary. Explain any necessary cast or narrowly scoped type suppression. Avoid annotations that repeat obvious local inference.
- Write logs, exceptions, comments and docstrings in English. Put localized user-facing strings in `botqraft/resources/lang/`. Public APIs use Sphinx `:param name:`, `:return:` and `:raises ExceptionType:` fields where applicable. Describe meaning, units, side effects and failure conditions; leave types in signatures.
- Use comments for constraints a reader cannot infer, especially platform quirks and concurrency. Skip mechanical descriptions of private helpers. Prefer named functions over expressions with hidden side effects. Avoid unused copies, repeated sorting, pass-through wrappers and speculative compatibility branches.

## Verify the change

From the repository root, install an editable checkout with `python -m pip install -e .` and development dependencies with `python -m pip install -r requirements.dev.txt` in a virtual environment.

- Run the smallest relevant pytest files, including callers. For example: `python -m pytest -q tests/test_value_objects.py tests/test_fault_matrix.py`. Use `tests/harness/` for deterministic network failures; isolate file and Git tests in temporary directories.
- For MCDR integration changes, run `python -m botqraft.compatibility.probes`. This checks local capabilities, not QQ account permissions or live delivery.
- For packaging changes, run `python -m build`. For VitePress pages, use `pnpm install --frozen-lockfile` when needed and `pnpm run docs:build`. Check changed anchors separately. Site prose is in Simplified Chinese.
- Use live QQ only with explicit permission. Give the maintainer exact steps and expected results. Report commands actually run, their results and any unverified behavior.

## Change control

Keep fixes separate from behavior-preserving refactors. Preserve unrelated working-tree changes. The review backlog is not permission to implement it. Ask before committing or pushing. Use one independently revertible change per commit and an English imperative subject of at most 72 characters, for example `fix: preserve explicit grants when saving fails`.
