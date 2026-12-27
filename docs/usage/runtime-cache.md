# Runtime Cache Management

When a single-file executable runs, the launcher extracts the payload into `<cache_base>/<sha256>`. It writes a `.complete` marker when extraction finishes.

## Default Cache Locations

`vacpack` uses each operating system's standard user cache directory:

| Platform | Default Runtime Base |
| :--- | :--- |
| Linux | `$XDG_CACHE_HOME/<app_name>/runtime` (or `~/.cache/<app_name>/runtime`) |
| macOS | `~/Library/Caches/<app_name>/runtime` |
| Windows | `%LOCALAPPDATA%\<app_name>\runtime` |

Set `<PREFIX>_RUNTIME_HOME` to override the cache directory on any platform. At launch, the launcher exports `<PREFIX>_RUNTIME_DIR`, `<PREFIX>_RUNTIME_HASH`, `<PREFIX>_RUNTIME_BASE`, `<PREFIX>_RUNTIME_MODE`, and `<PREFIX>_RUNTIME_BINARY`.

When launched through a relocatable archive wrapper (`<PREFIX>_RUNTIME_MODE=relocatable-archive`), `default_runtime_base` honors `<PREFIX>_RUNTIME_BASE`, `inspect_runtime_environment` clears `active_hash` and `runtime_binary`, and `prune_runtime_cache` returns without deleting files unless you pass an explicit `runtime_base`.

## Inspecting and Pruning Caches

Use `RuntimeCache` (`inspect_runtime_environment` or `prune_runtime_cache`) or the CLI to inspect cached versions and reclaim disk space. Pruning keeps the active `<PREFIX>_RUNTIME_HASH` intact:

```bash
vacpack runtime status --name myapp
vacpack runtime prune --name myapp --dry-run
vacpack runtime prune --name myapp
```
