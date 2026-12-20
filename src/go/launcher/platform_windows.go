//go:build windows

package main

import (
	"errors"
	"io/fs"
	"os"
	"syscall"
	"time"
)

const (
	winErrAccessDenied      syscall.Errno = 5
	winErrSharingViolation  syscall.Errno = 32
	winErrNotAReparsePoint  syscall.Errno = 4390
	winRenameMaxAttempts                  = 8
	winRenameInitialBackoff               = 25 * time.Millisecond
)

func isExecutableFile(info fs.FileInfo) bool {
	return info.Mode().IsRegular()
}

func isNotSymlinkOrDirErr(err error) bool {
	return errors.Is(err, syscall.EINVAL) ||
		errors.Is(err, syscall.ENOTDIR) ||
		errors.Is(err, winErrNotAReparsePoint)
}

func renameDirWithRetry(src, dst string) error {
	delay := winRenameInitialBackoff
	var lastErr error
	for attempt := 0; attempt < winRenameMaxAttempts; attempt++ {
		lastErr = os.Rename(src, dst)
		if lastErr == nil {
			return nil
		}
		if !errors.Is(lastErr, winErrAccessDenied) && !errors.Is(lastErr, winErrSharingViolation) {
			return lastErr
		}
		time.Sleep(delay)
		delay *= 2
	}
	return lastErr
}

func chmodExtractedFile(_ *os.File, _ fs.FileMode) error {
	return nil
}
