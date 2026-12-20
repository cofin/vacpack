# False-Positive Suppressions

- `FP-GO-01`: Warm-start `isCacheReady` intentionally stats `.complete` and `python3` without re-hashing the embedded payload. DO NOT FLAG as missing verification; SHA-256 is verified before extraction.
- `FP-GO-02`: `lock_unix.go` is Unix-only by design for the initial Linux targets. DO NOT FLAG missing Windows locking until Windows target support is scoped.
- `FP-GO-03`: `isCacheReady` intentionally runs both before and inside `withExclusiveLock` as double-checked locking. DO NOT FLAG as redundant stat calls.
