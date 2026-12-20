package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"syscall"
)

const (
	trailerMagic     = "VACPCK01"
	trailerSize      = 48
	configLenSize    = 4
	maxConfigSize    = 64 * 1024
	completeMarker   = ".complete"
	defaultPyRelpath = "python/bin/python3"
)

var baseScrubbedEnvKeys = []string{
	"PYTHONPATH",
	"PYTHONHOME",
	"PYTHONSTARTUP",
	"PYTHONINSPECT",
	"PYTHONUSERBASE",
	"PYTHONEXECUTABLE",
	"PYTHONPLATLIBDIR",
	"PYTHONOPTIMIZE",
	"PYTHONBREAKPOINT",
}

var systemCABundles = []string{
	"/etc/ssl/certs/ca-certificates.crt",
	"/etc/pki/tls/certs/ca-bundle.crt",
	"/etc/ssl/ca-bundle.pem",
	"/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
	"/etc/ssl/cert.pem",
}

type launchConfig struct {
	AppName         string `json:"app_name"`
	PythonModule    string `json:"python_module"`
	PythonMinor     string `json:"python_minor"`
	EnvPrefix       string `json:"env_prefix"`
	PythonRelpath   string `json:"python_relpath,omitempty"`
	ExtensionSubdir string `json:"extension_subdir,omitempty"`
}

func (c launchConfig) normalize() (launchConfig, error) {
	if c.AppName == "" || strings.ContainsAny(c.AppName, "/\\ \t\r\n") {
		return c, fmt.Errorf("invalid app_name %q", c.AppName)
	}
	if c.PythonModule == "" || strings.ContainsAny(c.PythonModule, " \t\r\n") {
		return c, fmt.Errorf("invalid python_module %q", c.PythonModule)
	}
	if c.PythonMinor == "" {
		return c, errors.New("missing python_minor in launch config")
	}
	if c.EnvPrefix == "" {
		c.EnvPrefix = strings.ToUpper(strings.ReplaceAll(c.AppName, "-", "_"))
	}
	if c.PythonRelpath == "" {
		c.PythonRelpath = defaultPyRelpath
	}
	if c.ExtensionSubdir == "" {
		c.ExtensionSubdir = filepath.ToSlash(filepath.Join("python", "share", c.AppName, "extensions"))
	}
	return c, nil
}

func (c launchConfig) envKey(suffix string) string {
	return c.EnvPrefix + "_" + suffix
}

type trailer struct {
	PayloadSize   uint64
	PayloadOffset int64
	SHA256        [32]byte
	Config        launchConfig
}

func readTrailer(r io.ReaderAt, fileSize int64) (trailer, error) {
	var parsed trailer
	minSize := int64(trailerSize + configLenSize)
	if fileSize < minSize {
		return parsed, fmt.Errorf("executable too small (%d bytes) for payload trailer", fileSize)
	}

	var buf [trailerSize]byte
	trailerStart := fileSize - trailerSize
	if _, err := r.ReadAt(buf[:], trailerStart); err != nil {
		return parsed, fmt.Errorf("read trailer: %w", err)
	}
	if string(buf[0:8]) != trailerMagic {
		return parsed, fmt.Errorf("missing %s payload trailer", trailerMagic)
	}
	parsed.PayloadSize = binary.LittleEndian.Uint64(buf[8:16])
	copy(parsed.SHA256[:], buf[16:48])

	var lenBuf [configLenSize]byte
	configLenStart := trailerStart - configLenSize
	if _, err := r.ReadAt(lenBuf[:], configLenStart); err != nil {
		return parsed, fmt.Errorf("read config length: %w", err)
	}
	configSize := uint64(binary.LittleEndian.Uint32(lenBuf[:]))
	if configSize == 0 || configSize > maxConfigSize || configSize > uint64(configLenStart) {
		return parsed, fmt.Errorf("invalid config size %d (file size %d)", configSize, fileSize)
	}

	configStart := configLenStart - int64(configSize)
	configBytes := make([]byte, configSize)
	if _, err := r.ReadAt(configBytes, configStart); err != nil {
		return parsed, fmt.Errorf("read config json: %w", err)
	}
	var cfg launchConfig
	if err := json.Unmarshal(configBytes, &cfg); err != nil {
		return parsed, fmt.Errorf("decode config json: %w", err)
	}
	cfg, err := cfg.normalize()
	if err != nil {
		return parsed, fmt.Errorf("invalid launch config: %w", err)
	}
	parsed.Config = cfg

	if parsed.PayloadSize == 0 || parsed.PayloadSize > uint64(configStart) {
		return parsed, fmt.Errorf("invalid payload size %d (file size %d)", parsed.PayloadSize, fileSize)
	}
	parsed.PayloadOffset = configStart - int64(parsed.PayloadSize)
	return parsed, nil
}

func resolveRuntimeBase(cfg launchConfig, getenv func(string) string, userHomeDir func() (string, error)) (string, error) {
	envKey := cfg.envKey("RUNTIME_HOME")
	raw := strings.TrimSpace(getenv(envKey))
	if raw == "" || raw == "~" || strings.HasPrefix(raw, "~/") {
		homeDir, err := userHomeDir()
		if err != nil {
			return "", fmt.Errorf("resolve home directory: %w", err)
		}
		if raw == "" {
			return filepath.Clean(filepath.Join(homeDir, "."+cfg.AppName, "runtime")), nil
		}
		if raw == "~" {
			return filepath.Clean(homeDir), nil
		}
		return filepath.Clean(filepath.Join(homeDir, raw[2:])), nil
	}
	abs, err := filepath.Abs(raw)
	if err != nil {
		return "", fmt.Errorf("resolve %s %q: %w", envKey, raw, err)
	}
	return abs, nil
}

func pythonBinaryPath(cfg launchConfig, targetDir string) string {
	return filepath.Join(targetDir, cfg.AppName, filepath.FromSlash(cfg.PythonRelpath))
}

func isCacheReady(cfg launchConfig, targetDir string) bool {
	markerInfo, err := os.Stat(filepath.Join(targetDir, completeMarker))
	if err != nil || !markerInfo.Mode().IsRegular() {
		return false
	}
	pyInfo, err := os.Stat(pythonBinaryPath(cfg, targetDir))
	if err != nil || !pyInfo.Mode().IsRegular() {
		return false
	}
	return pyInfo.Mode().Perm()&0o111 != 0
}

func ensureExtracted(exeFile io.ReaderAt, t trailer, baseDir string) (string, error) {
	hexHash := hex.EncodeToString(t.SHA256[:])
	targetDir := filepath.Join(baseDir, hexHash)
	if isCacheReady(t.Config, targetDir) {
		return targetDir, nil
	}

	if err := os.MkdirAll(baseDir, 0o700); err != nil {
		return "", fmt.Errorf("create runtime base directory %s: %w", baseDir, err)
	}

	lockPath := filepath.Join(baseDir, hexHash+".lock")
	err := withExclusiveLock(lockPath, func() error {
		if isCacheReady(t.Config, targetDir) {
			return nil
		}

		section := io.NewSectionReader(exeFile, t.PayloadOffset, int64(t.PayloadSize))
		hasher := sha256.New()
		if _, err := io.Copy(hasher, section); err != nil {
			return fmt.Errorf("hash payload: %w", err)
		}
		actualHash := hasher.Sum(nil)
		if !bytes.Equal(actualHash, t.SHA256[:]) {
			return fmt.Errorf(
				"payload SHA-256 mismatch: expected %s, got %s",
				hexHash,
				hex.EncodeToString(actualHash),
			)
		}
		if _, err := section.Seek(0, io.SeekStart); err != nil {
			return fmt.Errorf("rewind payload: %w", err)
		}

		if _, statErr := os.Lstat(targetDir); statErr == nil {
			if rmErr := os.RemoveAll(targetDir); rmErr != nil {
				return fmt.Errorf("clear incomplete runtime directory %s: %w", targetDir, rmErr)
			}
		}

		stagingPrefix := ".extract-" + hexHash + "-"
		baseEntries, readErr := os.ReadDir(baseDir)
		if readErr != nil {
			return fmt.Errorf("read runtime base directory %s: %w", baseDir, readErr)
		}
		for _, entry := range baseEntries {
			if strings.HasPrefix(entry.Name(), stagingPrefix) {
				orphanPath := filepath.Join(baseDir, entry.Name())
				if rmErr := os.RemoveAll(orphanPath); rmErr != nil {
					return fmt.Errorf("clear stale staging directory %s: %w", orphanPath, rmErr)
				}
			}
		}

		stagingDir, err := os.MkdirTemp(baseDir, stagingPrefix+"*")
		if err != nil {
			return fmt.Errorf("create staging directory: %w", err)
		}
		cleanupStaging := true
		defer func() {
			if cleanupStaging {
				_ = os.RemoveAll(stagingDir)
			}
		}()

		gzReader, err := gzip.NewReader(section)
		if err != nil {
			return fmt.Errorf("open gzip payload: %w", err)
		}
		if err := extractTarSafely(tar.NewReader(gzReader), stagingDir); err != nil {
			_ = gzReader.Close()
			return err
		}
		if err := gzReader.Close(); err != nil {
			return fmt.Errorf("close gzip stream: %w", err)
		}

		markerPath := filepath.Join(stagingDir, completeMarker)
		markerFile, err := os.OpenFile(markerPath, os.O_CREATE|os.O_WRONLY|os.O_EXCL, 0o644)
		if err != nil {
			return fmt.Errorf("create completion marker: %w", err)
		}
		_, writeErr := markerFile.WriteString(hexHash + "\n")
		closeErr := markerFile.Close()
		if writeErr != nil {
			return fmt.Errorf("write completion marker: %w", writeErr)
		}
		if closeErr != nil {
			return fmt.Errorf("close completion marker: %w", closeErr)
		}

		if !isCacheReady(t.Config, stagingDir) {
			return fmt.Errorf("extracted runtime missing executable python at %s", pythonBinaryPath(t.Config, targetDir))
		}

		if err := os.Rename(stagingDir, targetDir); err != nil {
			return fmt.Errorf("promote runtime directory %s: %w", targetDir, err)
		}
		cleanupStaging = false
		return nil
	})
	if err != nil {
		return "", err
	}
	return targetDir, nil
}

func isWithinDir(baseDir, candidate string) bool {
	rel, err := filepath.Rel(baseDir, candidate)
	if err != nil {
		return false
	}
	if rel == "." {
		return true
	}
	return rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator))
}

func safeJoinWithin(baseDir, rawName string) (string, error) {
	if rawName == "" || strings.ContainsRune(rawName, 0) || strings.ContainsRune(rawName, '\\') {
		return "", fmt.Errorf("invalid tar entry name %q", rawName)
	}
	if strings.HasPrefix(rawName, "/") || filepath.IsAbs(rawName) {
		return "", fmt.Errorf("refusing absolute tar path %q", rawName)
	}
	trimmed := strings.TrimSuffix(rawName, "/")
	if trimmed == "." {
		return baseDir, nil
	}
	for _, seg := range strings.Split(trimmed, "/") {
		if seg == ".." {
			return "", fmt.Errorf("refusing traversal tar path %q", rawName)
		}
	}
	joined := filepath.Clean(filepath.Join(baseDir, filepath.FromSlash(trimmed)))
	if !isWithinDir(baseDir, joined) {
		return "", fmt.Errorf("refusing escaping tar path %q", rawName)
	}
	return joined, nil
}

func ensureRealDirWithin(rootDir, absTarget string, mode fs.FileMode, create bool) error {
	rel, err := filepath.Rel(rootDir, absTarget)
	if err != nil {
		return fmt.Errorf("resolve relative directory %s: %w", absTarget, err)
	}
	if rel == "." {
		return nil
	}
	if rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return fmt.Errorf("refusing directory outside staging root: %s", absTarget)
	}
	cur := rootDir
	for _, part := range strings.Split(rel, string(filepath.Separator)) {
		if part == "" || part == "." {
			continue
		}
		cur = filepath.Join(cur, part)
		info, lstatErr := os.Lstat(cur)
		if lstatErr == nil {
			if info.Mode()&os.ModeSymlink != 0 {
				return fmt.Errorf("refusing symlink in directory path %s", cur)
			}
			if !info.IsDir() {
				return fmt.Errorf("non-directory component in path %s", cur)
			}
			continue
		}
		if !errors.Is(lstatErr, os.ErrNotExist) {
			return fmt.Errorf("stat directory %s: %w", cur, lstatErr)
		}
		if !create {
			return fmt.Errorf("missing directory %s: %w", cur, lstatErr)
		}
		if mkErr := os.Mkdir(cur, mode); mkErr != nil {
			return fmt.Errorf("create directory %s: %w", cur, mkErr)
		}
	}
	resolved, err := filepath.EvalSymlinks(absTarget)
	if err != nil {
		return fmt.Errorf("verify directory %s: %w", absTarget, err)
	}
	if !isWithinDir(rootDir, resolved) {
		return fmt.Errorf("refusing escaped directory %s", absTarget)
	}
	return nil
}

func removeExisting(rootHandle *os.Root, relSlash string) error {
	if err := rootHandle.Remove(relSlash); err != nil && !errors.Is(err, os.ErrNotExist) {
		return fmt.Errorf("remove existing entry %s: %w", relSlash, err)
	}
	return nil
}

func verifySymlinkWithin(realDest, symlinkPath string) error {
	const maxHops = 40
	target, err := os.Readlink(symlinkPath)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) || errors.Is(err, syscall.EINVAL) {
			return nil
		}
		return fmt.Errorf("read symlink %s: %w", symlinkPath, err)
	}
	if strings.HasPrefix(target, "/") || strings.ContainsRune(target, '\\') {
		return fmt.Errorf("refusing invalid or absolute symlink target %s -> %q", symlinkPath, target)
	}
	cur := filepath.Dir(symlinkPath)
	pending := strings.Split(target, "/")
	hops := 1
	for len(pending) > 0 {
		seg := pending[0]
		pending = pending[1:]
		if seg == "" || seg == "." {
			continue
		}
		if seg == ".." {
			if cur == realDest {
				return fmt.Errorf("refusing symlink resolving outside root %s -> %q", symlinkPath, target)
			}
			cur = filepath.Dir(cur)
			if !isWithinDir(realDest, cur) {
				return fmt.Errorf("refusing symlink resolving outside root %s -> %q", symlinkPath, target)
			}
			continue
		}
		next := filepath.Join(cur, seg)
		info, lstatErr := os.Lstat(next)
		if lstatErr != nil {
			if errors.Is(lstatErr, os.ErrNotExist) || errors.Is(lstatErr, syscall.ENOTDIR) {
				cur = next
				continue
			}
			return fmt.Errorf("stat symlink component %s: %w", next, lstatErr)
		}
		if info.Mode()&os.ModeSymlink != 0 {
			hops++
			if hops > maxHops {
				return fmt.Errorf("refusing symlink loop at %s", symlinkPath)
			}
			subTarget, readErr := os.Readlink(next)
			if readErr != nil {
				return fmt.Errorf("read symlink %s: %w", next, readErr)
			}
			if strings.HasPrefix(subTarget, "/") || strings.ContainsRune(subTarget, '\\') {
				return fmt.Errorf("refusing invalid or absolute symlink target %s -> %q", next, subTarget)
			}
			pending = append(strings.Split(subTarget, "/"), pending...)
			continue
		}
		cur = next
	}
	if !isWithinDir(realDest, cur) {
		return fmt.Errorf("refusing symlink resolving outside root %s -> %q", symlinkPath, target)
	}
	return nil
}

func extractTarSafely(tr *tar.Reader, destDir string) error {
	absDest, err := filepath.Abs(destDir)
	if err != nil {
		return fmt.Errorf("resolve staging directory: %w", err)
	}
	realDest, err := filepath.EvalSymlinks(absDest)
	if err != nil {
		return fmt.Errorf("canonicalize staging directory: %w", err)
	}
	rootHandle, err := os.OpenRoot(realDest)
	if err != nil {
		return fmt.Errorf("open staging root: %w", err)
	}
	defer rootHandle.Close()

	var createdSymlinks []string
	for {
		hdr, err := tr.Next()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return fmt.Errorf("read tar entry: %w", err)
		}

		switch hdr.Typeflag {
		case tar.TypeXHeader, tar.TypeXGlobalHeader, tar.TypeGNULongName, tar.TypeGNULongLink:
			continue
		}

		targetPath, err := safeJoinWithin(realDest, hdr.Name)
		if err != nil {
			return err
		}
		relPath, err := filepath.Rel(realDest, targetPath)
		if err != nil {
			return fmt.Errorf("resolve relative entry path %s: %w", targetPath, err)
		}
		relSlash := filepath.ToSlash(relPath)

		switch hdr.Typeflag {
		case tar.TypeDir:
			mode := fs.FileMode((hdr.Mode & 0o777) | 0o700)
			if err := ensureRealDirWithin(realDest, targetPath, mode, true); err != nil {
				return err
			}
		case tar.TypeReg:
			if targetPath == realDest {
				return errors.New("refusing regular file at archive root")
			}
			if err := ensureRealDirWithin(realDest, filepath.Dir(targetPath), 0o755, true); err != nil {
				return fmt.Errorf("create parent directory for %s: %w", targetPath, err)
			}
			mode := fs.FileMode(hdr.Mode & 0o777)
			if mode == 0 {
				mode = 0o644
			}
			if err := removeExisting(rootHandle, relSlash); err != nil {
				return err
			}
			out, err := rootHandle.OpenFile(relSlash, os.O_CREATE|os.O_WRONLY|os.O_EXCL, mode)
			if err != nil {
				return fmt.Errorf("create file %s: %w", targetPath, err)
			}
			_, copyErr := io.Copy(out, tr)
			chmodErr := out.Chmod(mode)
			closeErr := out.Close()
			if copyErr != nil {
				return fmt.Errorf("write file %s: %w", targetPath, copyErr)
			}
			if chmodErr != nil {
				return fmt.Errorf("chmod file %s: %w", targetPath, chmodErr)
			}
			if closeErr != nil {
				return fmt.Errorf("close file %s: %w", targetPath, closeErr)
			}
		case tar.TypeSymlink:
			if targetPath == realDest {
				return errors.New("refusing symlink at archive root")
			}
			if hdr.Linkname == "" || strings.ContainsRune(hdr.Linkname, 0) || strings.ContainsRune(hdr.Linkname, '\\') || strings.HasPrefix(hdr.Linkname, "/") || filepath.IsAbs(hdr.Linkname) {
				return fmt.Errorf("refusing invalid or absolute symlink target %q -> %q", hdr.Name, hdr.Linkname)
			}
			if err := ensureRealDirWithin(realDest, filepath.Dir(targetPath), 0o755, true); err != nil {
				return fmt.Errorf("create parent directory for symlink %s: %w", targetPath, err)
			}
			realParent, err := filepath.EvalSymlinks(filepath.Dir(targetPath))
			if err != nil || !isWithinDir(realDest, realParent) {
				return fmt.Errorf("refusing symlink with escaped parent %q", hdr.Name)
			}
			linkDest := filepath.Clean(filepath.Join(realParent, filepath.FromSlash(hdr.Linkname)))
			if !isWithinDir(realDest, linkDest) {
				return fmt.Errorf("refusing escaping symlink target %q -> %q", hdr.Name, hdr.Linkname)
			}
			if err := removeExisting(rootHandle, relSlash); err != nil {
				return err
			}
			if err := os.Symlink(hdr.Linkname, targetPath); err != nil {
				return fmt.Errorf("create symlink %s: %w", targetPath, err)
			}
			if err := verifySymlinkWithin(realDest, targetPath); err != nil {
				_ = rootHandle.Remove(relSlash)
				return err
			}
			createdSymlinks = append(createdSymlinks, targetPath)
		case tar.TypeLink:
			if targetPath == realDest {
				return errors.New("refusing hardlink at archive root")
			}
			linkTarget, err := safeJoinWithin(realDest, hdr.Linkname)
			if err != nil {
				return fmt.Errorf("refusing unsafe hardlink target %q -> %q: %w", hdr.Name, hdr.Linkname, err)
			}
			if linkTarget == realDest {
				return fmt.Errorf("refusing hardlink to archive root %q -> %q", hdr.Name, hdr.Linkname)
			}
			if err := ensureRealDirWithin(realDest, filepath.Dir(linkTarget), 0o755, false); err != nil {
				return fmt.Errorf("refusing unsafe hardlink target %q -> %q: %w", hdr.Name, hdr.Linkname, err)
			}
			realLinkTarget, err := filepath.EvalSymlinks(linkTarget)
			if err != nil || !isWithinDir(realDest, realLinkTarget) || realLinkTarget == realDest {
				return fmt.Errorf("refusing hardlink escaping staging directory %q -> %q", hdr.Name, hdr.Linkname)
			}
			if err := ensureRealDirWithin(realDest, filepath.Dir(targetPath), 0o755, true); err != nil {
				return fmt.Errorf("create parent directory for hardlink %s: %w", targetPath, err)
			}
			if err := removeExisting(rootHandle, relSlash); err != nil {
				return err
			}
			if err := os.Link(realLinkTarget, targetPath); err != nil {
				return fmt.Errorf("create hardlink %s: %w", targetPath, err)
			}
		default:
			return fmt.Errorf("refusing unsupported tar entry type %q for %q", hdr.Typeflag, hdr.Name)
		}
	}
	for _, symlinkPath := range createdSymlinks {
		if err := verifySymlinkWithin(realDest, symlinkPath); err != nil {
			return err
		}
	}
	return nil
}

func resolveDefaultSSLCertFile(cfg launchConfig, bundleRoot string, candidates []string) string {
	for _, candidate := range candidates {
		if info, err := os.Stat(candidate); err == nil && !info.IsDir() {
			return candidate
		}
	}
	bundled := filepath.Join(bundleRoot, "python", "lib", "python"+cfg.PythonMinor, "site-packages", "certifi", "cacert.pem")
	if info, err := os.Stat(bundled); err == nil && !info.IsDir() {
		return bundled
	}
	return ""
}

func resolveDefaultExtensionDir(cfg launchConfig, bundleRoot string) string {
	extDir := filepath.Join(bundleRoot, filepath.FromSlash(cfg.ExtensionSubdir))
	if info, err := os.Stat(extDir); err == nil && info.IsDir() {
		return extDir
	}
	return ""
}

func buildPythonEnv(cfg launchConfig, baseEnv []string, targetDir, baseDir, hexHash, exePath string) []string {
	scrubbed := make(map[string]struct{}, len(baseScrubbedEnvKeys)+4)
	for _, k := range baseScrubbedEnvKeys {
		scrubbed[k] = struct{}{}
	}
	modeKey := cfg.envKey("RUNTIME_MODE")
	hashKey := cfg.envKey("RUNTIME_HASH")
	baseKey := cfg.envKey("RUNTIME_BASE")
	binaryKey := cfg.envKey("RUNTIME_BINARY")
	extKey := cfg.envKey("EXTENSION_PATH")
	scrubbed[modeKey] = struct{}{}
	scrubbed[hashKey] = struct{}{}
	scrubbed[baseKey] = struct{}{}
	scrubbed[binaryKey] = struct{}{}

	result := make([]string, 0, len(baseEnv)+6)
	seen := make(map[string]bool, 2)

	for _, entry := range baseEnv {
		key, val, ok := strings.Cut(entry, "=")
		if !ok {
			continue
		}
		if _, drop := scrubbed[key]; drop {
			continue
		}
		if key == "SSL_CERT_FILE" || key == extKey {
			if val == "" {
				continue
			}
			seen[key] = true
		}
		result = append(result, entry)
	}

	bundleRoot := filepath.Join(targetDir, cfg.AppName)
	defaults := [2][2]string{
		{"SSL_CERT_FILE", resolveDefaultSSLCertFile(cfg, bundleRoot, systemCABundles)},
		{extKey, resolveDefaultExtensionDir(cfg, bundleRoot)},
	}
	for _, pair := range defaults {
		if !seen[pair[0]] && pair[1] != "" {
			result = append(result, pair[0]+"="+pair[1])
		}
	}

	result = append(
		result,
		modeKey+"=go-onefile",
		hashKey+"="+hexHash,
		baseKey+"="+baseDir,
		binaryKey+"="+exePath,
	)
	return result
}

func run() error {
	exePath, err := os.Executable()
	if err != nil {
		return fmt.Errorf("locate executable: %w", err)
	}
	if resolved, err := filepath.EvalSymlinks(exePath); err == nil {
		exePath = resolved
	}

	exeFile, err := os.Open(exePath)
	if err != nil {
		return fmt.Errorf("open executable %s: %w", exePath, err)
	}
	defer exeFile.Close()

	info, err := exeFile.Stat()
	if err != nil {
		return fmt.Errorf("stat executable %s: %w", exePath, err)
	}

	t, err := readTrailer(exeFile, info.Size())
	if err != nil {
		return err
	}

	baseDir, err := resolveRuntimeBase(t.Config, os.Getenv, os.UserHomeDir)
	if err != nil {
		return err
	}

	targetDir, err := ensureExtracted(exeFile, t, baseDir)
	if err != nil {
		return err
	}

	hexHash := hex.EncodeToString(t.SHA256[:])
	pythonBin := pythonBinaryPath(t.Config, targetDir)
	argv := make([]string, 0, 5+len(os.Args))
	argv = append(argv, pythonBin, "-P", "-s", "-m", t.Config.PythonModule)
	if len(os.Args) > 1 {
		argv = append(argv, os.Args[1:]...)
	}
	env := buildPythonEnv(t.Config, os.Environ(), targetDir, baseDir, hexHash, exePath)
	return execProcess(pythonBin, argv, env)
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintf(os.Stderr, "vacpack launcher error: %v\n", err)
		os.Exit(1)
	}
}
