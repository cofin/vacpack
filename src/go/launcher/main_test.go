package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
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
	cfg, err := (launchConfig{
		AppName:      "demo",
		PythonModule: "demo",
		PythonMinor:  "3.13",
		PathPrepend:  []string{"bin"},
		Env: map[string]string{
			"DEMO_RUNTIME_MODE": "hijack",
			"DEMO_RUNTIME_HASH": "hijack",
			"DEMO_RUNTIME_HOME": "/custom/home",
			"PATH":              "/hijack",
		},
	}).normalize()
	if err != nil {
		t.Fatalf("normalize: %v", err)
	}
	base := []string{
		"PYTHONPATH=/evil",
		"LD_AUDIT=/evil.so",
		"DYLD_FRAMEWORK_PATH=/evil",
		"DEMO_RUNTIME_MODE=fake",
	}
	env := buildPythonEnvForOS(cfg, base, t.TempDir(), "/base", "abc", "/bin/demo", runtime.GOOS == "windows")
	for _, forbidden := range []string{"PYTHONPATH=/evil", "LD_AUDIT=/evil.so", "DYLD_FRAMEWORK_PATH=/evil", "DEMO_RUNTIME_MODE=hijack", "DEMO_RUNTIME_HASH=hijack", "PATH=/hijack"} {
		if slices.Contains(env, forbidden) {
			t.Fatalf("forbidden env entry present: %q", forbidden)
		}
	}
	if !slices.Contains(env, "DEMO_RUNTIME_MODE=onefile") {
		t.Fatal("expected DEMO_RUNTIME_MODE=onefile")
	}
	if !slices.Contains(env, "DEMO_RUNTIME_HASH=abc") {
		t.Fatal("expected DEMO_RUNTIME_HASH=abc")
	}
	if !slices.Contains(env, "DEMO_RUNTIME_HOME=/custom/home") {
		t.Fatal("expected DEMO_RUNTIME_HOME to be preserved")
	}
	pathCount := 0
	for _, entry := range env {
		if strings.HasPrefix(entry, "PATH=") {
			pathCount++
		}
	}
	if pathCount != 1 {
		t.Fatalf("expected 1 synthesized PATH entry, got %d in %v", pathCount, env)
	}
}

func TestResolveRuntimeBaseUsesUserCacheDirAndOverrides(t *testing.T) {
	cfg, err := (launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.13"}).normalize()
	if err != nil {
		t.Fatalf("normalize: %v", err)
	}

	root := t.TempDir()
	userCache := filepath.Join(root, "user-cache")
	userHome := filepath.Join(root, "user-home")

	got, err := resolveRuntimeBase(
		cfg,
		func(string) string { return "" },
		func() (string, error) { return "  " + userCache + "  ", nil },
		func() (string, error) { return userHome, nil },
	)
	if err != nil {
		t.Fatalf("resolveRuntimeBase default: %v", err)
	}
	want := filepath.Join(userCache, "demo", "runtime")
	if got != want {
		t.Fatalf("got %q, want %q", got, want)
	}

	relFallback, err := resolveRuntimeBase(
		cfg,
		func(string) string { return "" },
		func() (string, error) { return "relative/cache", nil },
		func() (string, error) { return userHome, nil },
	)
	if err != nil {
		t.Fatalf("resolveRuntimeBase relative fallback: %v", err)
	}
	if !strings.HasPrefix(relFallback, userHome) {
		t.Fatalf("expected relative userCacheDir fallback under %q, got %q", userHome, relFallback)
	}

	override, err := resolveRuntimeBase(
		cfg,
		func(k string) string {
			if k == "DEMO_RUNTIME_HOME" {
				return "~/custom-cache"
			}
			return ""
		},
		func() (string, error) { return "", errors.New("unused") },
		func() (string, error) { return userHome, nil },
	)
	if err != nil {
		t.Fatalf("resolveRuntimeBase override: %v", err)
	}
	if override != filepath.Join(userHome, "custom-cache") {
		t.Fatalf("unexpected override %q", override)
	}
}

func TestBuildPythonEnvWiresPathPrependBundleRootAndScrubsHostVars(t *testing.T) {
	targetDir := t.TempDir()
	bundleRoot := filepath.Join(targetDir, "demo")

	cfg, err := (launchConfig{
		AppName:      "demo",
		PythonModule: "demo.cli",
		PythonMinor:  "3.14t",
		PathPrepend:  []string{"runtimes/bun"},
		Env:          map[string]string{"APP_ROOT": "${BUNDLE_ROOT}/app"},
	}).normalize()
	if err != nil {
		t.Fatalf("normalize: %v", err)
	}

	baseEnv := []string{
		"Path=C:\\Windows\\System32",
		"PythonPath=C:\\evil",
		"VIRTUAL_ENV=C:\\venv",
		"DYLD_LIBRARY_PATH=/evil",
	}
	env := buildPythonEnvForOS(cfg, baseEnv, targetDir, "/base", "abc", "/bin/demo", true)

	for _, entry := range env {
		if strings.HasPrefix(strings.ToUpper(entry), "PYTHONPATH=") ||
			strings.HasPrefix(strings.ToUpper(entry), "VIRTUAL_ENV=") ||
			strings.HasPrefix(strings.ToUpper(entry), "DYLD_LIBRARY_PATH=") {
			t.Fatalf("expected host var scrubbed, found %q", entry)
		}
	}

	wantPathPrefix := "Path=" + filepath.Join(bundleRoot, "runtimes", "bun") + ";C:\\Windows\\System32"
	if !slices.Contains(env, wantPathPrefix) {
		t.Fatalf("expected %q in env %v", wantPathPrefix, env)
	}
	if !slices.Contains(env, "APP_ROOT="+bundleRoot+"/app") {
		t.Fatalf("expected expanded APP_ROOT in env %v", env)
	}
	if !slices.Contains(env, "DEMO_RUNTIME_DIR="+bundleRoot) {
		t.Fatalf("expected DEMO_RUNTIME_DIR in env %v", env)
	}
	if !slices.Contains(env, "PYTHONDONTWRITEBYTECODE=1") {
		t.Fatalf("expected PYTHONDONTWRITEBYTECODE=1 in env %v", env)
	}
}

func TestBuildExecCommandHandlesSafePathFlagAndLaunchModes(t *testing.T) {
	cfg310, err := (launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.10"}).normalize()
	if err != nil {
		t.Fatalf("normalize 3.10: %v", err)
	}
	_, argv310 := buildExecCommand(cfg310, "/bundle", "/bundle/python/bin/python3", "/bin/demo", []string{"--help"})
	if slices.Contains(argv310, "-P") {
		t.Fatalf("did not expect -P for Python 3.10: %v", argv310)
	}

	cfg314t, err := (launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.14t"}).normalize()
	if err != nil {
		t.Fatalf("normalize 3.14t: %v", err)
	}
	_, argv314t := buildExecCommand(cfg314t, "/bundle", "/bundle/python/bin/python3", "/bin/demo", nil)
	if !slices.Contains(argv314t, "-P") {
		t.Fatalf("expected -P for Python 3.14t: %v", argv314t)
	}

	cfgEntry, err := (launchConfig{AppName: "demo", EntryPoint: "demo.cli:App.main", PythonMinor: "3.13"}).normalize()
	if err != nil {
		t.Fatalf("normalize entry_point: %v", err)
	}
	_, argvEntry := buildExecCommand(cfgEntry, "/bundle", "/bundle/python/bin/python3", "/bin/demo", []string{"--flag"})
	if !slices.Contains(argvEntry, "-c") || !slices.Contains(argvEntry, "/bin/demo") || argvEntry[len(argvEntry)-1] != "--flag" {
		t.Fatalf("unexpected entry_point argv: %v", argvEntry)
	}

	cfgExec, err := (launchConfig{AppName: "demo", ExecRelpath: "bin/server", PythonMinor: "3.13"}).normalize()
	if err != nil {
		t.Fatalf("normalize exec: %v", err)
	}
	execBin, argvExec := buildExecCommand(cfgExec, "/bundle", "/bundle/python/bin/python3", "/bin/demo", []string{"--port", "8080"})
	wantBin := filepath.Join("/bundle", "bin", "server")
	if execBin != wantBin || len(argvExec) != 3 || argvExec[0] != wantBin {
		t.Fatalf("unexpected exec command: %q %v", execBin, argvExec)
	}
}

func TestLaunchConfigNormalizeRejectsInvalidPaths(t *testing.T) {
	badConfigs := []launchConfig{
		{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", PathPrepend: []string{"../escape"}},
		{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", PathPrepend: []string{""}},
		{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", WorkingDir: "/abs/path"},
		{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", PythonRelpath: "../python"},
		{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", PythonRelpath: "/usr/bin/python3"},
		{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", ExtensionSubdir: "../ext"},
		{AppName: "bad:name", PythonModule: "demo", PythonMinor: "3.13"},
		{AppName: "bad\x00name", PythonModule: "demo", PythonMinor: "3.13"},
		{AppName: "demo", PythonModule: "demo", PythonMinor: "../3.13"},
		{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13/bin"},
		{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13 1"},
		{AppName: "demo", PythonModule: "demo", EntryPoint: "demo:main", PythonMinor: "3.13"},
		{AppName: "demo", EntryPoint: "demo.cli", PythonMinor: "3.13"},
		{AppName: "demo", EntryPoint: "demo.cli:main;import os", PythonMinor: "3.13"},
		{AppName: "demo", EntryPoint: "1bad:main", PythonMinor: "3.13"},
		{AppName: "demo", PythonMinor: "3.13"},
	}
	for _, cfg := range badConfigs {
		if _, err := cfg.normalize(); err == nil {
			t.Fatalf("expected normalize error for %+v", cfg)
		}
	}
}

func TestResolveDefaultSSLCertFileNormalizesPythonMinor(t *testing.T) {
	for _, tc := range []struct {
		minor string
		dir   string
	}{
		{minor: "3.13.15", dir: "python3.13"},
		{minor: "3.14t", dir: "python3.14t"},
		{minor: "3.14.7t", dir: "python3.14t"},
	} {
		bundleRoot := t.TempDir()
		certPath := filepath.Join(bundleRoot, "python", "lib", tc.dir, "site-packages", "certifi", "cacert.pem")
		if err := os.MkdirAll(filepath.Dir(certPath), 0o755); err != nil {
			t.Fatalf("mkdir %s: %v", tc.minor, err)
		}
		if err := os.WriteFile(certPath, []byte("cert"), 0o644); err != nil {
			t.Fatalf("write %s: %v", tc.minor, err)
		}
		cfg := launchConfig{AppName: "demo", PythonModule: "demo", PythonMinor: tc.minor}
		if got := resolveDefaultSSLCertFile(cfg, bundleRoot, nil); got != certPath {
			t.Fatalf("minor=%s: got %q, want %q", tc.minor, got, certPath)
		}
	}
}

func makeTar(t *testing.T, files map[string]struct {
	body string
	mode int64
}) []byte {
	t.Helper()
	var buf bytes.Buffer
	tw := tar.NewWriter(&buf)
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
	return buf.Bytes()
}

func buildZstdRawFrame(payload []byte, windowDesc byte, useWindowDesc bool) []byte {
	var buf bytes.Buffer
	var magic [4]byte
	binary.LittleEndian.PutUint32(magic[:], zstdFrameMagic)
	buf.Write(magic[:])
	if useWindowDesc {
		buf.WriteByte(0x00)
		buf.WriteByte(windowDesc)
	} else {
		buf.WriteByte(0xA0)
		var fcs [4]byte
		binary.LittleEndian.PutUint32(fcs[:], uint32(len(payload)))
		buf.Write(fcs[:])
	}

	const maxBlock = 128 << 10
	if len(payload) == 0 {
		buf.Write([]byte{0x01, 0x00, 0x00})
		return buf.Bytes()
	}
	for off := 0; off < len(payload); off += maxBlock {
		end := off + maxBlock
		last := uint32(0)
		if end >= len(payload) {
			end = len(payload)
			last = 1
		}
		chunk := payload[off:end]
		hdr := (uint32(len(chunk)) << 3) | last
		buf.WriteByte(byte(hdr))
		buf.WriteByte(byte(hdr >> 8))
		buf.WriteByte(byte(hdr >> 16))
		buf.Write(chunk)
	}
	return buf.Bytes()
}

func buildZstdSkippableFrame(body []byte) []byte {
	var buf bytes.Buffer
	var hdr [8]byte
	binary.LittleEndian.PutUint32(hdr[0:4], zstdSkipMagicMin)
	binary.LittleEndian.PutUint32(hdr[4:8], uint32(len(body)))
	buf.Write(hdr[:])
	buf.Write(body)
	return buf.Bytes()
}

func TestOpenPayloadReaderAndEnsureExtractedZstd(t *testing.T) {
	files := map[string]struct {
		body string
		mode int64
	}{
		"demo/python/bin/python3": {body: "#!/bin/sh\necho zstd\n", mode: 0o755},
	}
	tarBytes := makeTar(t, files)
	cfg := launchConfig{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", EnvPrefix: "DEMO"}

	const eightMiBWindow = byte((13 << 3) | 0)
	mid := len(tarBytes) / 2
	multiFrame := append(
		buildZstdRawFrame(tarBytes[:mid], eightMiBWindow, true),
		buildZstdRawFrame(tarBytes[mid:], 0, false)...,
	)
	withSkippable := append(
		buildZstdSkippableFrame([]byte("vacpack-meta")),
		buildZstdRawFrame(tarBytes, eightMiBWindow, true)...,
	)

	cases := []struct {
		name    string
		payload []byte
	}{
		{name: "single raw frame 8MiB window", payload: buildZstdRawFrame(tarBytes, eightMiBWindow, true)},
		{name: "single segment frame", payload: buildZstdRawFrame(tarBytes, 0, false)},
		{name: "multi frame", payload: multiFrame},
		{name: "leading skippable frame", payload: withSkippable},
	}

	if zstdPath, err := exec.LookPath("zstd"); err == nil {
		cmd := exec.Command(zstdPath, "--check", "-q", "-c")
		cmd.Stdin = bytes.NewReader(tarBytes)
		compressed, runErr := cmd.Output()
		if runErr != nil {
			t.Fatalf("zstd CLI compression failed: %v", runErr)
		}
		cases = append(cases, struct {
			name    string
			payload []byte
		}{name: "zstd CLI round trip", payload: compressed})
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			section := io.NewSectionReader(bytes.NewReader(tc.payload), 0, int64(len(tc.payload)))
			r, closeFn, err := openPayloadReader(section)
			if err != nil {
				t.Fatalf("openPayloadReader: %v", err)
			}
			gotTar, err := io.ReadAll(r)
			if err != nil {
				_ = closeFn()
				t.Fatalf("read zstd stream: %v", err)
			}
			if err := closeFn(); err != nil {
				t.Fatalf("close zstd stream: %v", err)
			}
			if !bytes.Equal(gotTar, tarBytes) {
				t.Fatalf("decompressed tar mismatch: got %d bytes, want %d bytes", len(gotTar), len(tarBytes))
			}

			bundle := buildTestBundle(t, []byte("STUB"), tc.payload, cfg)
			tr, err := readTrailer(bytes.NewReader(bundle), int64(len(bundle)))
			if err != nil {
				t.Fatalf("readTrailer: %v", err)
			}
			targetDir, err := ensureExtracted(bytes.NewReader(bundle), tr, t.TempDir())
			if err != nil {
				t.Fatalf("ensureExtracted: %v", err)
			}
			gotFile, err := os.ReadFile(filepath.Join(targetDir, "demo/python/bin/python3"))
			if err != nil {
				t.Fatalf("read extracted file: %v", err)
			}
			if string(gotFile) != "#!/bin/sh\necho zstd\n" {
				t.Fatalf("unexpected extracted content: %q", string(gotFile))
			}
		})
	}
}

func TestOpenPayloadReaderZstdWindowAndFormatChecks(t *testing.T) {
	const (
		eightMiBWindow = byte((13 << 3) | 0)
		nineMiBWindow  = byte((13 << 3) | 1)
	)
	accepted := buildZstdRawFrame([]byte("ok"), eightMiBWindow, true)
	if _, closeFn, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(accepted), 0, int64(len(accepted)))); err != nil {
		t.Fatalf("expected 8 MiB window accepted, got %v", err)
	} else {
		_ = closeFn()
	}

	oversized := buildZstdRawFrame([]byte("too-big"), nineMiBWindow, true)
	if _, _, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(oversized), 0, int64(len(oversized)))); err == nil || !strings.Contains(err.Error(), "8 MiB") {
		t.Fatalf("expected 8 MiB limit error for 9 MiB window, got %v", err)
	}

	skipOversized := append(buildZstdSkippableFrame([]byte("meta")), oversized...)
	if _, _, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(skipOversized), 0, int64(len(skipOversized)))); err == nil || !strings.Contains(err.Error(), "8 MiB") {
		t.Fatalf("expected 8 MiB limit error after skippable frame, got %v", err)
	}

	var badSkip [8]byte
	binary.LittleEndian.PutUint32(badSkip[0:4], zstdSkipMagicMin)
	binary.LittleEndian.PutUint32(badSkip[4:8], 0xFFFFFFFF)
	if _, _, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(badSkip[:]), 0, int64(len(badSkip)))); err == nil {
		t.Fatal("expected error for skippable frame exceeding payload bounds")
	}

	truncZstd := []byte{0x28, 0xb5, 0x2f, 0xfd, 0x00}
	if _, _, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(truncZstd), 0, int64(len(truncZstd)))); err == nil {
		t.Fatal("expected error for truncated zstd window descriptor")
	}

	singleSegOK := []byte{0x28, 0xb5, 0x2f, 0xfd, 0xa0, 0x00, 0x00, 0x80, 0x00, 0x01, 0x00, 0x00}
	if _, closeFn, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(singleSegOK), 0, int64(len(singleSegOK)))); err != nil {
		t.Fatalf("expected 8 MiB single-segment frame accepted, got %v", err)
	} else {
		_ = closeFn()
	}

	singleSegTooBig := []byte{0x28, 0xb5, 0x2f, 0xfd, 0xa0, 0x01, 0x00, 0x80, 0x00, 0x01, 0x00, 0x00}
	if _, _, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(singleSegTooBig), 0, int64(len(singleSegTooBig)))); err == nil || !strings.Contains(err.Error(), "8 MiB") {
		t.Fatalf("expected 8 MiB limit error for single-segment frame > 8 MiB, got %v", err)
	}

	singleSegWithDictTooBig := []byte{0x28, 0xb5, 0x2f, 0xfd, 0xa2, 0x34, 0x12, 0x00, 0x00, 0x90, 0x00}
	if _, _, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(singleSegWithDictTooBig), 0, int64(len(singleSegWithDictTooBig)))); err == nil || !strings.Contains(err.Error(), "8 MiB") {
		t.Fatalf("expected 8 MiB limit error for single-segment frame with dict ID > 8 MiB, got %v", err)
	}

	for _, bad := range [][]byte{{}, {0x28}, {0x28, 0xb5, 0x2f}, []byte("BZh9data"), {0x00, 0x00, 0x00, 0x00}} {
		if _, _, err := openPayloadReader(io.NewSectionReader(bytes.NewReader(bad), 0, int64(len(bad)))); err == nil || !strings.Contains(err.Error(), "unsupported payload compression format") {
			t.Fatalf("input %x: expected unsupported compression format error, got %v", bad, err)
		}
	}
}

func TestEnsureExtractedRejectsHashMismatchAndMissingExecRelpath(t *testing.T) {
	cfg := launchConfig{AppName: "demo", PythonModule: "demo", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	payload := makeTarGz(t, map[string]struct {
		body string
		mode int64
	}{
		"demo/python/bin/python3": {body: "#!/bin/sh\n", mode: 0o755},
	})
	raw := buildTestBundle(t, []byte("STUB"), payload, cfg)
	raw[4] ^= 0xFF
	tr, err := readTrailer(bytes.NewReader(raw), int64(len(raw)))
	if err != nil {
		t.Fatalf("readTrailer: %v", err)
	}
	if _, err := ensureExtracted(bytes.NewReader(raw), tr, t.TempDir()); err == nil || !strings.Contains(err.Error(), "SHA-256 mismatch") {
		t.Fatalf("expected SHA-256 mismatch error, got %v", err)
	}

	execCfg := launchConfig{AppName: "demo", ExecRelpath: "bin/server", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	rawExec := buildTestBundle(t, []byte("STUB"), payload, execCfg)
	trExec, err := readTrailer(bytes.NewReader(rawExec), int64(len(rawExec)))
	if err != nil {
		t.Fatalf("readTrailer exec: %v", err)
	}
	if _, err := ensureExtracted(bytes.NewReader(rawExec), trExec, t.TempDir()); err == nil || !strings.Contains(err.Error(), filepath.Join("demo", "bin", "server")) {
		t.Fatalf("expected missing exec_relpath error referencing bin/server, got %v", err)
	}
}
