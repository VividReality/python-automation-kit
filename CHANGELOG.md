# Changelog

## Unreleased (public release)
- Packaged with `pyproject.toml`; tests run under plain `python -m unittest`.
- Added `examples/webhook_demo.py` and tests for log redaction, webhook rejection paths, retry hooks, the scaffolder and the example.
- Templates rewritten as neutral project documentation; screenshot and video helper scripts removed.

## 0.2.0 (2026-12-13)
- New `autokit/server.py`: exclusive port bind (`SO_EXCLUSIVEADDRUSE` on Windows), so a second process cannot silently share the port.
- `IdempotencyStore.mark` rolls back after a duplicate, so the SQLite write lock is released.
- The router passes `client_ip`, turns handler exceptions into a 500 response, and knows more reason phrases.
- `MultiNotifier.last_errors` exposes each channel's error.
- Outbox file names are unique, and the outbox channel name can be set.
- SQLite stores use WAL mode.
- `Config.flag` treats a blank value as the default.
- Deployment template warns about Cloud Run's temporary filesystem.

## 0.1.0
- Initial kit.
