# Runtime Cache Management

When a single-file executable runs, the launcher extracts the embedded payload into a content-addressed directory `<cache_base>/<sha256>` and writes a `.complete` marker once extraction finishes.

## Default Cache Locations

`vacpack` uses OS-standard cache directories matching Go's `os.UserCacheDir()`:

| Platform | Default Runtime Base |
| :--- | :--- |
| Linux | `$XDG_CACHE_HOME/<app_name>/runtime` (or `~/.cache/<app_name>/runtime`) |
| macOS | `~/Library/Caches/<app_name>/runtime` |
| Windows | `%LOCALAPPDATA%\<app_name>\runtime` |

Set `<PREFIX>_RUNTIME_HOME` to override the cache directory on any platform. At launch, the launcher exports `<PREFIX>_RUNTIME_DIR`, `<PREFIX>_RUNTIME_HASH`, `<PREFIX>_RUNTIME_BASE`, `<PREFIX>_RUNTIME_MODE`, and `<PREFIX>_RUNTIME_BINARY`.

## Inspecting and Pruning Caches

Use `RuntimeCache` (`inspect_runtime_environment` / `prune_runtime_cache`) or the CLI to inspect cached versions and reclaim disk space while keeping the active `<PREFIX>_RUNTIME_HASH` intact:

```bash
vacpack runtime status --app-name myapp
vacpack runtime prune --app-name myapp --dry-run
vacpack runtime prune --app-name myapp
```
