# False-Positive Suppressions

- `FP-GO-01`: Warm-start `isCacheReady` intentionally stats `.complete` and the target executable without re-hashing the embedded payload. DO NOT FLAG as missing verification; SHA-256 is verified before extraction.
- `FP-GO-02`: `platform_windows.go::renameDirWithRetry` and `lock_windows.go::execProcess` (Win32 Job Object + `LockFileEx`) intentionally use bounded exponential backoff and raw `syscall.NewLazyDLL` calls so the launcher remains stdlib-only (`CGO_ENABLED=0`) and resilient to Windows Defender scans. DO NOT FLAG as reinventing `x/sys/windows`.
- `FP-GO-03`: `isCacheReady` intentionally runs both before and inside `withExclusiveLock` as double-checked locking. DO NOT FLAG as redundant stat calls.
