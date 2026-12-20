//go:build unix

package main

import (
	"errors"
	"io/fs"
	"os"
	"syscall"
)

func isExecutableFile(info fs.FileInfo) bool {
	return info.Mode().IsRegular() && info.Mode().Perm()&0o111 != 0
}

func isNotSymlinkOrDirErr(err error) bool {
	return errors.Is(err, syscall.EINVAL) || errors.Is(err, syscall.ENOTDIR)
}

func renameDirWithRetry(src, dst string) error {
	return os.Rename(src, dst)
}

func chmodExtractedFile(f *os.File, mode fs.FileMode) error {
	return f.Chmod(mode)
}
