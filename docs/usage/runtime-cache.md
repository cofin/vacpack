# Runtime Cache Management

When a onefile executable runs, the Go launcher extracts the embedded payload into `<PREFIX>_RUNTIME_HOME/<sha256>` (defaulting to `~/.<app_name>/runtime/<sha256>`) and marks completion with a `.complete` file.

Use `inspect_runtime_environment` and `prune_runtime_cache` (or `vacpack runtime status` / `vacpack runtime prune`) to inspect cached versions and reclaim disk space safely while keeping the active `<PREFIX>_RUNTIME_HASH` intact.

```bash
vacpack runtime status --app-name myapp
vacpack runtime prune --app-name myapp --dry-run
vacpack runtime prune --app-name myapp
```
