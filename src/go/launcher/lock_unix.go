//go:build unix

package main

import (
	"errors"
	"fmt"
	"os"
	"syscall"
)

func withExclusiveLock(lockPath string, fn func() error) error {
	lockFile, err := os.OpenFile(lockPath, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return fmt.Errorf("open runtime lock %s: %w", lockPath, err)
	}
	defer lockFile.Close()

	for {
		err = syscall.Flock(int(lockFile.Fd()), syscall.LOCK_EX)
		if err == nil {
			break
		}
		if !errors.Is(err, syscall.EINTR) {
			return fmt.Errorf("acquire runtime lock %s: %w", lockPath, err)
		}
	}
	defer func() {
		_ = syscall.Flock(int(lockFile.Fd()), syscall.LOCK_UN)
	}()

	return fn()
}

func execProcess(binary string, argv []string, env []string) error {
	return syscall.Exec(binary, argv, env)
}
