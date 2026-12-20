package main

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"testing"
)

func TestWithExclusiveLockRunsCallbackAndPropagatesErrors(t *testing.T) {
	lockPath := filepath.Join(t.TempDir(), "runtime.lock")
	ran := false
	if err := withExclusiveLock(lockPath, func() error {
		ran = true
		return nil
	}); err != nil {
		t.Fatalf("withExclusiveLock failed: %v", err)
	}
	if !ran {
		t.Fatal("expected callback to run")
	}

	errBoom := errors.New("boom")
	err := withExclusiveLock(lockPath, func() error {
		return errBoom
	})
	if !errors.Is(err, errBoom) {
		t.Fatalf("expected %v, got %v", errBoom, err)
	}
}

func TestRenameDirWithRetryPromotesDirectory(t *testing.T) {
	root := t.TempDir()
	src := filepath.Join(root, "staging")
	dst := filepath.Join(root, "final")
	if err := os.MkdirAll(src, 0o755); err != nil {
		t.Fatalf("mkdir staging: %v", err)
	}
	if err := os.WriteFile(filepath.Join(src, "marker.txt"), []byte("ok"), 0o644); err != nil {
		t.Fatalf("write marker: %v", err)
	}

	if err := renameDirWithRetry(src, dst); err != nil {
		t.Fatalf("renameDirWithRetry failed: %v", err)
	}
	if _, err := os.Stat(filepath.Join(dst, "marker.txt")); err != nil {
		t.Fatalf("missing promoted marker: %v", err)
	}
}

func TestIsExecutableFileChecksMode(t *testing.T) {
	dir := t.TempDir()
	execPath := filepath.Join(dir, "tool")
	if err := os.WriteFile(execPath, []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatalf("write exec file: %v", err)
	}
	execInfo, err := os.Stat(execPath)
	if err != nil {
		t.Fatalf("stat exec file: %v", err)
	}
	if !isExecutableFile(execInfo) {
		t.Fatal("expected executable file to return true")
	}

	if runtime.GOOS != "windows" {
		plainPath := filepath.Join(dir, "plain.txt")
		if err := os.WriteFile(plainPath, []byte("hello"), 0o644); err != nil {
			t.Fatalf("write plain file: %v", err)
		}
		if err := os.Chmod(plainPath, 0o644); err != nil {
			t.Fatalf("chmod plain file: %v", err)
		}
		plainInfo, err := os.Stat(plainPath)
		if err != nil {
			t.Fatalf("stat plain file: %v", err)
		}
		if isExecutableFile(plainInfo) {
			t.Fatal("expected non-executable file to return false on unix")
		}
	}
}
