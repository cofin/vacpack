package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func buildTestBundle(t *testing.T, stub, payload []byte, cfg launchConfig) []byte {
	t.Helper()
	cfgBytes, err := json.Marshal(cfg)
	if err != nil {
		t.Fatalf("marshal config: %v", err)
	}
	sum := sha256.Sum256(payload)
	var out bytes.Buffer
	out.Write(stub)
	out.Write(payload)
	out.Write(cfgBytes)

	var lenBuf [configLenSize]byte
	binary.LittleEndian.PutUint32(lenBuf[:], uint32(len(cfgBytes)))
	out.Write(lenBuf[:])

	var tr [trailerSize]byte
	copy(tr[0:8], trailerMagic)
	binary.LittleEndian.PutUint64(tr[8:16], uint64(len(payload)))
	copy(tr[16:48], sum[:])
	out.Write(tr[:])
	return out.Bytes()
}

func makeTarGz(t *testing.T, files map[string]struct {
	body string
	mode int64
}) []byte {
	t.Helper()
	var buf bytes.Buffer
	gz := gzip.NewWriter(&buf)
	tw := tar.NewWriter(gz)
	for name, f := range files {
		hdr := &tar.Header{
			Name:     name,
			Mode:     f.mode,
			Size:     int64(len(f.body)),
			Typeflag: tar.TypeReg,
		}
		if err := tw.WriteHeader(hdr); err != nil {
			t.Fatalf("write header %s: %v", name, err)
		}
		if _, err := tw.Write([]byte(f.body)); err != nil {
			t.Fatalf("write body %s: %v", name, err)
		}
	}
	if err := tw.Close(); err != nil {
		t.Fatalf("close tar: %v", err)
	}
	if err := gz.Close(); err != nil {
		t.Fatalf("close gzip: %v", err)
	}
	return buf.Bytes()
}

func TestReadTrailerRoundTrip(t *testing.T) {
	cfg := launchConfig{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	stub := []byte("ELF-STUB-BYTES")
	payload := []byte("compressed-tar-bytes")
	raw := buildTestBundle(t, stub, payload, cfg)

	got, err := readTrailer(bytes.NewReader(raw), int64(len(raw)))
	if err != nil {
		t.Fatalf("readTrailer failed: %v", err)
	}
	if got.PayloadOffset != int64(len(stub)) {
		t.Fatalf("offset = %d, want %d", got.PayloadOffset, len(stub))
	}
	if got.PayloadSize != uint64(len(payload)) {
		t.Fatalf("size = %d, want %d", got.PayloadSize, len(payload))
	}
	if got.Config.AppName != "demo" || got.Config.EnvPrefix != "DEMO" {
		t.Fatalf("unexpected config: %+v", got.Config)
	}
}

func TestReadTrailerRejectsBadMagic(t *testing.T) {
	raw := make([]byte, trailerSize+configLenSize+16)
	if _, err := readTrailer(bytes.NewReader(raw), int64(len(raw))); err == nil {
		t.Fatal("expected error for missing magic")
	}
}

func TestEnsureExtractedAndCacheHit(t *testing.T) {
	cfg := launchConfig{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	payload := makeTarGz(t, map[string]struct {
		body string
		mode int64
	}{
		"demo/python/bin/python3": {body: "#!/bin/sh\n", mode: 0o755},
	})
	raw := buildTestBundle(t, []byte("STUB"), payload, cfg)
	tr, err := readTrailer(bytes.NewReader(raw), int64(len(raw)))
	if err != nil {
		t.Fatalf("readTrailer: %v", err)
	}
	baseDir := t.TempDir()
	first, err := ensureExtracted(bytes.NewReader(raw), tr, baseDir)
	if err != nil {
		t.Fatalf("first extract: %v", err)
	}
	second, err := ensureExtracted(bytes.NewReader(raw), tr, baseDir)
	if err != nil {
		t.Fatalf("second extract: %v", err)
	}
	if first != second {
		t.Fatalf("cache dir changed: %s vs %s", first, second)
	}
	if _, err := os.Stat(filepath.Join(first, completeMarker)); err != nil {
		t.Fatalf("missing complete marker: %v", err)
	}
}

func TestBuildPythonEnvScrubsHostPythonVars(t *testing.T) {
	cfg, err := (launchConfig{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13"}).normalize()
	if err != nil {
		t.Fatalf("normalize: %v", err)
	}
	env := buildPythonEnv(cfg, []string{"PATH=/usr/bin", "PYTHONPATH=/evil", "DEMO_RUNTIME_MODE=fake"}, t.TempDir(), "/base", "abc", "/bin/demo")
	if slices.Contains(env, "PYTHONPATH=/evil") {
		t.Fatal("PYTHONPATH was not scrubbed")
	}
	if !slices.Contains(env, "DEMO_RUNTIME_MODE=go-onefile") {
		t.Fatal("expected DEMO_RUNTIME_MODE=go-onefile")
	}
}
