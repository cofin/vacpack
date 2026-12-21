package main

import (
	"archive/tar"
	"bytes"
	"testing"
)

func TestSafeJoinWithinRejectsWindowsHazardsAndTraversal(t *testing.T) {
	base := t.TempDir()
	badPaths := []string{
		"C:/evil.txt",
		"c:relative.txt",
		"//server/share/file.txt",
		"/etc/passwd",
		"../escape.txt",
		"pkg/CON.py",
		"pkg/CON .py",
		"pkg/NUL .txt",
		"pkg/nul",
		"pkg/COM1.txt",
		"pkg/LPT9",
		"pkg/trailing.",
		"pkg/trailing ",
	}
	for _, raw := range badPaths {
		if _, err := safeJoinWithin(base, raw); err == nil {
			t.Fatalf("expected safeJoinWithin to reject %q", raw)
		}
	}

	if _, err := safeJoinWithin(base, "demo/python/bin/python3"); err != nil {
		t.Fatalf("unexpected error for valid path: %v", err)
	}
}

func TestExtractTarSafelyRejectsReservedDeviceNamesAndEscapingSymlinks(t *testing.T) {
	var buf bytes.Buffer
	tw := tar.NewWriter(&buf)
	if err := tw.WriteHeader(&tar.Header{
		Name:     "demo/pkg/CON.py",
		Mode:     0o644,
		Size:     2,
		Typeflag: tar.TypeReg,
	}); err != nil {
		t.Fatalf("write header: %v", err)
	}
	if _, err := tw.Write([]byte("ok")); err != nil {
		t.Fatalf("write body: %v", err)
	}
	if err := tw.Close(); err != nil {
		t.Fatalf("close tar: %v", err)
	}

	if err := extractTarSafely(tar.NewReader(bytes.NewReader(buf.Bytes())), t.TempDir()); err == nil {
		t.Fatal("expected extractTarSafely to reject reserved Windows device name")
	}

	var symBuf bytes.Buffer
	stw := tar.NewWriter(&symBuf)
	if err := stw.WriteHeader(&tar.Header{
		Name:     "demo/link",
		Linkname: "../../etc/passwd",
		Typeflag: tar.TypeSymlink,
	}); err != nil {
		t.Fatalf("write symlink header: %v", err)
	}
	if err := stw.Close(); err != nil {
		t.Fatalf("close symlink tar: %v", err)
	}
	if err := extractTarSafely(tar.NewReader(bytes.NewReader(symBuf.Bytes())), t.TempDir()); err == nil {
		t.Fatal("expected extractTarSafely to reject escaping symlink")
	}
}

func makeRawTar(t *testing.T, headers []*tar.Header) []byte {
	t.Helper()
	var buf bytes.Buffer
	tw := tar.NewWriter(&buf)
	for _, hdr := range headers {
		if err := tw.WriteHeader(hdr); err != nil {
			t.Fatalf("write header %s: %v", hdr.Name, err)
		}
	}
	if err := tw.Close(); err != nil {
		t.Fatalf("close tar: %v", err)
	}
	return buf.Bytes()
}

func TestExtractTarSafelyRejectsChainedSymlinksLoopsHardlinksAndFifos(t *testing.T) {
	chain := makeRawTar(t, []*tar.Header{
		{Name: "sub/deep/link", Linkname: "../hop/..", Typeflag: tar.TypeSymlink},
		{Name: "sub/hop", Linkname: "..", Typeflag: tar.TypeSymlink},
	})
	if err := extractTarSafely(tar.NewReader(bytes.NewReader(chain)), t.TempDir()); err == nil {
		t.Fatal("expected rejection of reverse-order two-pass symlink escape")
	}

	loop := makeRawTar(t, []*tar.Header{
		{Name: "a", Linkname: "b", Typeflag: tar.TypeSymlink},
		{Name: "b", Linkname: "a", Typeflag: tar.TypeSymlink},
	})
	if err := extractTarSafely(tar.NewReader(bytes.NewReader(loop)), t.TempDir()); err == nil {
		t.Fatal("expected rejection of symlink loop exceeding hop cap")
	}

	hardlink := makeRawTar(t, []*tar.Header{
		{Name: "demo/hard", Linkname: "../../etc/passwd", Typeflag: tar.TypeLink},
	})
	if err := extractTarSafely(tar.NewReader(bytes.NewReader(hardlink)), t.TempDir()); err == nil {
		t.Fatal("expected rejection of escaping hardlink")
	}

	fifo := makeRawTar(t, []*tar.Header{
		{Name: "demo/pipe", Mode: 0o600, Typeflag: tar.TypeFifo},
	})
	if err := extractTarSafely(tar.NewReader(bytes.NewReader(fifo)), t.TempDir()); err == nil {
		t.Fatal("expected rejection of FIFO tar entry")
	}
}
