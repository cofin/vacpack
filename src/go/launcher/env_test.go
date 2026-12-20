package main

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func TestResolveRuntimeBaseUsesUserCacheDirAndOverrides(t *testing.T) {
	cfg, err := (launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.13"}).normalize()
	if err != nil {
		t.Fatalf("normalize: %v", err)
	}

	got, err := resolveRuntimeBase(
		cfg,
		func(string) string { return "" },
		func() (string, error) { return "/tmp/user-cache", nil },
		func() (string, error) { return "/tmp/user-home", nil },
	)
	if err != nil {
		t.Fatalf("resolveRuntimeBase default: %v", err)
	}
	want := filepath.Join("/tmp/user-cache", "demo", "runtime")
	if got != want {
		t.Fatalf("got %q, want %q", got, want)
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
		func() (string, error) { return "/tmp/user-home", nil },
	)
	if err != nil {
		t.Fatalf("resolveRuntimeBase override: %v", err)
	}
	if override != filepath.Join("/tmp/user-home", "custom-cache") {
		t.Fatalf("unexpected override %q", override)
	}
}

func TestBuildPythonEnvWiresPathPrependBundleRootAndScrubsHostVars(t *testing.T) {
	targetDir := t.TempDir()
	bundleRoot := filepath.Join(targetDir, "demo")
	certPath := filepath.Join(bundleRoot, "python", "Lib", "site-packages", "certifi", "cacert.pem")
	if err := os.MkdirAll(filepath.Dir(certPath), 0o755); err != nil {
		t.Fatalf("mkdir certifi: %v", err)
	}
	if err := os.WriteFile(certPath, []byte("cert"), 0o644); err != nil {
		t.Fatalf("write cert: %v", err)
	}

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
	_, argv310 := buildExecCommand(cfg310, "/bundle", "/bundle/python/bin/python3", []string{"--help"})
	if slices.Contains(argv310, "-P") {
		t.Fatalf("did not expect -P for Python 3.10: %v", argv310)
	}

	cfg314t, err := (launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.14t"}).normalize()
	if err != nil {
		t.Fatalf("normalize 3.14t: %v", err)
	}
	_, argv314t := buildExecCommand(cfg314t, "/bundle", "/bundle/python/bin/python3", nil)
	if !slices.Contains(argv314t, "-P") {
		t.Fatalf("expected -P for Python 3.14t: %v", argv314t)
	}

	cfgExec, err := (launchConfig{AppName: "demo", ExecRelpath: "bin/server", PythonMinor: "3.13"}).normalize()
	if err != nil {
		t.Fatalf("normalize exec: %v", err)
	}
	execBin, argvExec := buildExecCommand(cfgExec, "/bundle", "/bundle/python/bin/python3", []string{"--port", "8080"})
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
		{AppName: "demo", PythonMinor: "3.13"},
	}
	for _, cfg := range badConfigs {
		if _, err := cfg.normalize(); err == nil {
			t.Fatalf("expected normalize error for %+v", cfg)
		}
	}
}
