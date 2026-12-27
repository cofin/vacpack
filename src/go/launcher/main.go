package main

import (
	"archive/tar"
	"bufio"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"

	"github.com/cofin/vacpack/launcher/internal/zstd"
)

const (
	trailerMagic     = "VACPCK01"
	trailerSize      = 48
	configLenSize    = 4
	maxConfigSize    = 64 * 1024
	completeMarker   = ".complete"
	defaultPyRelpath = "python/bin/python3"
	payloadBufSize   = 64 << 10
	maxZstdWindow    = 8 << 20
	zstdFrameMagic   = 0xFD2FB528
	zstdSkipMagicMin = 0x184D2A50
	zstdSkipMagicMax = 0x184D2A5F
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
	"VIRTUAL_ENV",
}

var systemCABundles = []string{
	"/etc/ssl/certs/ca-certificates.crt",
	"/etc/pki/tls/certs/ca-bundle.crt",
	"/etc/ssl/ca-bundle.pem",
	"/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
	"/etc/ssl/cert.pem",
}

type launchConfig struct {
	AppName         string            `json:"app_name"`
	PythonModule    string            `json:"python_module"`
	EntryPoint      string            `json:"entry_point,omitempty"`
	PythonMinor     string            `json:"python_minor"`
	EnvPrefix       string            `json:"env_prefix"`
	PythonRelpath   string            `json:"python_relpath,omitempty"`
	ExtensionSubdir string            `json:"extension_subdir,omitempty"`
	PathPrepend     []string          `json:"path_prepend,omitempty"`
	Env             map[string]string `json:"env,omitempty"`
	PythonScript    string            `json:"python_script,omitempty"`
	ExecRelpath     string            `json:"exec_relpath,omitempty"`
	WorkingDir      string            `json:"working_dir,omitempty"`
	PythonPath      []string          `json:"python_path,omitempty"`
}

func isPythonIdentifierPart(seg string) bool {
	if seg == "" {
		return false
	}
	for i := 0; i < len(seg); i++ {
		ch := seg[i]
		isLetter := (ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || ch == '_'
		isDigit := ch >= '0' && ch <= '9'
		if i == 0 && !isLetter {
			return false
		}
		if i > 0 && !isLetter && !isDigit {
			return false
		}
	}
	return true
}

func isDottedPythonPath(raw string) bool {
	if raw == "" {
		return false
	}
	for _, seg := range strings.Split(raw, ".") {
		if !isPythonIdentifierPart(seg) {
			return false
		}
	}
	return true
}

func validateEntryPoint(raw string) error {
	if raw == "" {
		return nil
	}
	modName, attrPath, ok := strings.Cut(raw, ":")
	if !ok || strings.Contains(attrPath, ":") || !isDottedPythonPath(modName) || !isDottedPythonPath(attrPath) {
		return fmt.Errorf("invalid entry_point %q (expected module.path:callable)", raw)
	}
	return nil
}

func validateRelBundlePath(raw, fieldName string, allowEmpty bool) (string, error) {
	if raw == "" {
		if allowEmpty {
			return "", nil
		}
		return "", fmt.Errorf("empty %s path", fieldName)
	}
	if strings.HasPrefix(raw, "/") || strings.ContainsAny(raw, "\\:\x00") {
		return "", fmt.Errorf("invalid %s path %q", fieldName, raw)
	}
	var cleaned []string
	for _, seg := range strings.Split(raw, "/") {
		if seg == "" || seg == "." {
			continue
		}
		if seg == ".." {
			return "", fmt.Errorf("escaping %s path %q", fieldName, raw)
		}
		cleaned = append(cleaned, seg)
	}
	if len(cleaned) == 0 {
		return "", fmt.Errorf("invalid %s path %q", fieldName, raw)
	}
	return strings.Join(cleaned, "/"), nil
}

func (c launchConfig) normalize() (launchConfig, error) {
	if c.AppName == "" || c.AppName == "." || c.AppName == ".." || strings.ContainsAny(c.AppName, "/\\: \t\r\n\x00") {
		return c, fmt.Errorf("invalid app_name %q", c.AppName)
	}
	modeCount := 0
	for _, m := range []string{c.PythonModule, c.EntryPoint, c.PythonScript, c.ExecRelpath} {
		if m != "" {
			modeCount++
		}
	}
	if modeCount == 0 {
		return c, errors.New("launch config requires at least one of python_module, entry_point, python_script, or exec_relpath")
	}
	if modeCount > 1 {
		return c, errors.New("launch config accepts only one of python_module, entry_point, python_script, or exec_relpath")
	}
	if c.PythonModule != "" && strings.ContainsAny(c.PythonModule, " \t\r\n") {
		return c, fmt.Errorf("invalid python_module %q", c.PythonModule)
	}
	if err := validateEntryPoint(c.EntryPoint); err != nil {
		return c, err
	}
	if c.PythonMinor == "" || c.PythonMinor == "." || strings.Contains(c.PythonMinor, "..") || strings.ContainsAny(c.PythonMinor, "/\\ \t\r\n\x00") {
		return c, fmt.Errorf("invalid python_minor %q in launch config", c.PythonMinor)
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

	var err error
	if c.PythonRelpath, err = validateRelBundlePath(c.PythonRelpath, "python_relpath", false); err != nil {
		return c, err
	}
	if c.ExtensionSubdir, err = validateRelBundlePath(c.ExtensionSubdir, "extension_subdir", false); err != nil {
		return c, err
	}
	if c.PythonScript, err = validateRelBundlePath(c.PythonScript, "python_script", true); err != nil {
		return c, err
	}
	if c.ExecRelpath, err = validateRelBundlePath(c.ExecRelpath, "exec_relpath", true); err != nil {
		return c, err
	}
	if c.WorkingDir, err = validateRelBundlePath(c.WorkingDir, "working_dir", true); err != nil {
		return c, err
	}
	for i, item := range c.PathPrepend {
		norm, err := validateRelBundlePath(item, "path_prepend", false)
		if err != nil {
			return c, err
		}
		c.PathPrepend[i] = norm
	}
	for i, item := range c.PythonPath {
		norm, err := validateRelBundlePath(item, "python_path", false)
		if err != nil {
			return c, err
		}
		c.PythonPath[i] = norm
	}
	for k := range c.Env {
		if k == "" || strings.ContainsAny(k, "=\x00") {
			return c, fmt.Errorf("invalid env key %q", k)
		}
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
	regionStart, regionEnd, err := locateTrailerBounds(r, fileSize)
	if err != nil {
		return parsed, err
	}
	minSize := int64(trailerSize + configLenSize)
	if regionEnd < regionStart || regionEnd-regionStart < minSize {
		return parsed, fmt.Errorf("executable too small (%d bytes) for payload trailer", fileSize)
	}

	var buf [trailerSize]byte
	trailerStart := regionEnd - trailerSize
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
	availForConfig := uint64(configLenStart - regionStart)
	if configSize == 0 || configSize > maxConfigSize || configSize > availForConfig {
		return parsed, fmt.Errorf("invalid config size %d (file size %d)", configSize, fileSize)
	}

	configStart := configLenStart - int64(configSize)
	configBytes := make([]byte, configSize)
	if _, err := r.ReadAt(configBytes, configStart); err != nil {
		return parsed, fmt.Errorf("read config json: %w", err)
	}
	cfg, err := decodeLaunchConfig(configBytes)
	if err != nil {
		return parsed, fmt.Errorf("decode config json: %w", err)
	}
	cfg, err = cfg.normalize()
	if err != nil {
		return parsed, fmt.Errorf("invalid launch config: %w", err)
	}
	parsed.Config = cfg

	availForPayload := uint64(configStart - regionStart)
	if parsed.PayloadSize == 0 || parsed.PayloadSize > availForPayload {
		return parsed, fmt.Errorf("invalid payload size %d (file size %d)", parsed.PayloadSize, fileSize)
	}
	parsed.PayloadOffset = configStart - int64(parsed.PayloadSize)
	return parsed, nil
}

func resolveRuntimeBase(
	cfg launchConfig,
	getenv func(string) string,
	userCacheDir func() (string, error),
	userHomeDir func() (string, error),
) (string, error) {
	envKey := cfg.envKey("RUNTIME_HOME")
	raw := strings.TrimSpace(getenv(envKey))
	if raw != "" {
		if raw == "~" || strings.HasPrefix(raw, "~/") || strings.HasPrefix(raw, `~\`) {
			homeDir, err := userHomeDir()
			if err != nil {
				return "", fmt.Errorf("resolve home directory: %w", err)
			}
			if raw == "~" {
				return filepath.Clean(homeDir), nil
			}
			return filepath.Clean(filepath.Join(homeDir, filepath.FromSlash(strings.ReplaceAll(raw[2:], `\`, "/")))), nil
		}
		abs, err := filepath.Abs(raw)
		if err != nil {
			return "", fmt.Errorf("resolve %s %q: %w", envKey, raw, err)
		}
		return abs, nil
	}

	if cacheDir, err := userCacheDir(); err == nil {
		trimmed := strings.TrimSpace(cacheDir)
		if trimmed != "" && filepath.IsAbs(trimmed) {
			return filepath.Clean(filepath.Join(trimmed, cfg.AppName, "runtime")), nil
		}
	}
	homeDir, err := userHomeDir()
	if err != nil {
		return "", fmt.Errorf("resolve home directory: %w", err)
	}
	if runtime.GOOS == "windows" {
		return filepath.Clean(filepath.Join(homeDir, "AppData", "Local", cfg.AppName, "runtime")), nil
	}
	if runtime.GOOS == "darwin" {
		return filepath.Clean(filepath.Join(homeDir, "Library", "Caches", cfg.AppName, "runtime")), nil
	}
	return filepath.Clean(filepath.Join(homeDir, ".cache", cfg.AppName, "runtime")), nil
}

func pythonBinaryPath(cfg launchConfig, targetDir string) string {
	return filepath.Join(targetDir, cfg.AppName, filepath.FromSlash(cfg.PythonRelpath))
}

func targetBinaryPath(cfg launchConfig, targetDir string) string {
	if cfg.ExecRelpath != "" {
		return filepath.Join(targetDir, cfg.AppName, filepath.FromSlash(cfg.ExecRelpath))
	}
	return pythonBinaryPath(cfg, targetDir)
}

func isCacheReady(cfg launchConfig, targetDir string) bool {
	markerInfo, err := os.Stat(filepath.Join(targetDir, completeMarker))
	if err != nil || !markerInfo.Mode().IsRegular() {
		return false
	}
	pyInfo, err := os.Stat(targetBinaryPath(cfg, targetDir))
	if err != nil {
		return false
	}
	return isExecutableFile(pyInfo)
}

func validateZstdWindow(r io.ReaderAt, size int64) error {
	if size < 0 {
		return fmt.Errorf("invalid zstd payload size %d", size)
	}
	limit := uint64(size)
	var offset uint64
	var buf [4]byte
	var desc [1]byte

	for {
		if limit-offset < 4 {
			return errors.New("zstd stream missing data frame")
		}
		if _, err := r.ReadAt(buf[:], int64(offset)); err != nil {
			return fmt.Errorf("read zstd frame header: %w", err)
		}
		magic := binary.LittleEndian.Uint32(buf[:])
		if magic >= zstdSkipMagicMin && magic <= zstdSkipMagicMax {
			if limit-offset < 8 {
				return errors.New("truncated zstd skippable frame header")
			}
			if _, err := r.ReadAt(buf[:], int64(offset+4)); err != nil {
				return fmt.Errorf("read zstd skippable frame size: %w", err)
			}
			skipSize := uint64(binary.LittleEndian.Uint32(buf[:]))
			if skipSize > limit-(offset+8) {
				return errors.New("zstd skippable frame exceeds payload bounds")
			}
			offset += 8 + skipSize
			continue
		}
		if magic != zstdFrameMagic {
			return fmt.Errorf("invalid zstd frame magic 0x%08x", magic)
		}
		if limit-offset < 5 {
			return errors.New("truncated zstd frame header descriptor")
		}
		if _, err := r.ReadAt(desc[:], int64(offset+4)); err != nil {
			return fmt.Errorf("read zstd frame header descriptor: %w", err)
		}
		fhd := desc[0]
		var windowSize uint64
		if fhd&0x20 == 0 {
			if limit-offset < 6 {
				return errors.New("truncated zstd window descriptor")
			}
			if _, err := r.ReadAt(desc[:], int64(offset+5)); err != nil {
				return fmt.Errorf("read zstd window descriptor: %w", err)
			}
			wd := desc[0]
			exponent := wd >> 3
			mantissa := wd & 0x7
			windowBase := uint64(1) << (10 + exponent)
			windowSize = windowBase + (windowBase>>3)*uint64(mantissa)
		} else {
			var dictIDSize uint64
			if didFlag := fhd & 0x3; didFlag != 0 {
				dictIDSize = uint64(1) << (didFlag - 1)
			}
			fcsSize := uint64(1) << (fhd >> 6)
			if limit-(offset+5) < dictIDSize+fcsSize {
				return errors.New("truncated zstd frame content size")
			}
			var fcsBuf [8]byte
			if _, err := r.ReadAt(fcsBuf[:fcsSize], int64(offset+5+dictIDSize)); err != nil {
				return fmt.Errorf("read zstd frame content size: %w", err)
			}
			windowSize = binary.LittleEndian.Uint64(fcsBuf[:])
			if fcsSize == 2 {
				windowSize += 256
			}
		}
		if windowSize > maxZstdWindow {
			return fmt.Errorf("zstd window size %d exceeds %d-byte (8 MiB) limit", windowSize, maxZstdWindow)
		}
		return nil
	}
}

func openPayloadReader(section *io.SectionReader) (io.Reader, func() error, error) {
	br := bufio.NewReaderSize(section, payloadBufSize)
	prefix2, err := br.Peek(2)
	if err != nil {
		return nil, nil, fmt.Errorf("unsupported payload compression format: %w", err)
	}
	if prefix2[0] == 0x1f && prefix2[1] == 0x8b {
		gzReader, err := gzip.NewReader(br)
		if err != nil {
			return nil, nil, fmt.Errorf("open gzip payload: %w", err)
		}
		return gzReader, gzReader.Close, nil
	}

	prefix4, err := br.Peek(4)
	if err != nil {
		return nil, nil, fmt.Errorf("unsupported payload compression format (read %d bytes): %w", len(prefix4), err)
	}
	magic := binary.LittleEndian.Uint32(prefix4)
	if magic == zstdFrameMagic || (magic >= zstdSkipMagicMin && magic <= zstdSkipMagicMax) {
		if err := validateZstdWindow(section, section.Size()); err != nil {
			return nil, nil, err
		}
		zr := zstd.NewReader(br)
		return zr, func() error { return nil }, nil
	}
	return nil, nil, fmt.Errorf(
		"unsupported payload compression format (magic 0x%02x%02x%02x%02x)",
		prefix4[0],
		prefix4[1],
		prefix4[2],
		prefix4[3],
	)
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

		payloadReader, closePayload, err := openPayloadReader(section)
		if err != nil {
			return err
		}
		if err := extractTarSafely(tar.NewReader(payloadReader), stagingDir); err != nil {
			_ = closePayload()
			return err
		}
		if err := closePayload(); err != nil {
			return fmt.Errorf("close payload stream: %w", err)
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
			return fmt.Errorf("extracted runtime missing executable at %s", targetBinaryPath(t.Config, stagingDir))
		}

		if err := renameDirWithRetry(stagingDir, targetDir); err != nil {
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

func normalizePythonMinorDir(pythonMinor string) string {
	cleaned := strings.TrimSpace(pythonMinor)
	freethreaded := strings.HasSuffix(cleaned, "t")
	base := strings.TrimSuffix(cleaned, "t")
	parts := strings.Split(base, ".")
	minor := base
	if len(parts) >= 2 {
		minor = parts[0] + "." + parts[1]
	}
	if freethreaded {
		return minor + "t"
	}
	return minor
}

func resolveDefaultSSLCertFile(cfg launchConfig, bundleRoot string, candidates []string) string {
	for _, candidate := range candidates {
		if info, err := os.Stat(candidate); err == nil && !info.IsDir() {
			return candidate
		}
	}
	pyMinor := normalizePythonMinorDir(cfg.PythonMinor)
	bundledCandidates := []string{
		filepath.Join(bundleRoot, "python", "lib", "python"+pyMinor, "site-packages", "certifi", "cacert.pem"),
		filepath.Join(bundleRoot, "python", "Lib", "site-packages", "certifi", "cacert.pem"),
	}
	for _, bundled := range bundledCandidates {
		if info, err := os.Stat(bundled); err == nil && !info.IsDir() {
			return bundled
		}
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

func normalizeEnvKey(key string, caseInsensitive bool) string {
	if caseInsensitive {
		return strings.ToUpper(key)
	}
	return key
}

func buildPythonEnvForOS(
	cfg launchConfig,
	baseEnv []string,
	targetDir, baseDir, hexHash, exePath string,
	caseInsensitive bool,
) []string {
	scrubbed := make(map[string]struct{}, len(baseScrubbedEnvKeys)+6)
	for _, k := range baseScrubbedEnvKeys {
		scrubbed[normalizeEnvKey(k, caseInsensitive)] = struct{}{}
	}
	modeKey := cfg.envKey("RUNTIME_MODE")
	hashKey := cfg.envKey("RUNTIME_HASH")
	baseKey := cfg.envKey("RUNTIME_BASE")
	dirKey := cfg.envKey("RUNTIME_DIR")
	binaryKey := cfg.envKey("RUNTIME_BINARY")
	extKey := cfg.envKey("EXTENSION_PATH")
	launcherOwned := make(map[string]struct{}, 5)
	for _, k := range []string{modeKey, hashKey, baseKey, dirKey, binaryKey} {
		nk := normalizeEnvKey(k, caseInsensitive)
		scrubbed[nk] = struct{}{}
		launcherOwned[nk] = struct{}{}
	}

	bundleRoot := filepath.Join(targetDir, cfg.AppName)
	var prependPaths []string
	for _, rel := range cfg.PathPrepend {
		prependPaths = append(prependPaths, filepath.Join(bundleRoot, filepath.FromSlash(rel)))
	}
	pathListSep := string(os.PathListSeparator)
	if caseInsensitive {
		pathListSep = ";"
	}

	result := make([]string, 0, len(baseEnv)+len(cfg.Env)+8)
	seen := make(map[string]bool, 8)
	pathUpdated := false

	for _, entry := range baseEnv {
		key, val, ok := strings.Cut(entry, "=")
		if !ok {
			continue
		}
		normKey := normalizeEnvKey(key, caseInsensitive)
		if _, drop := scrubbed[normKey]; drop || strings.HasPrefix(normKey, "LD_") || strings.HasPrefix(normKey, "DYLD_") {
			continue
		}
		if normKey == normalizeEnvKey("PATH", caseInsensitive) && len(prependPaths) > 0 {
			prefix := strings.Join(prependPaths, pathListSep)
			if val != "" {
				result = append(result, key+"="+prefix+pathListSep+val)
			} else {
				result = append(result, key+"="+prefix)
			}
			pathUpdated = true
			seen[normKey] = true
			continue
		}
		if normKey == normalizeEnvKey("SSL_CERT_FILE", caseInsensitive) || normKey == normalizeEnvKey(extKey, caseInsensitive) {
			if val == "" {
				continue
			}
		}
		seen[normKey] = true
		result = append(result, entry)
	}

	if len(prependPaths) > 0 && !pathUpdated {
		result = append(result, "PATH="+strings.Join(prependPaths, pathListSep))
		seen[normalizeEnvKey("PATH", caseInsensitive)] = true
	}

	if len(cfg.PythonPath) > 0 {
		pyPaths := make([]string, 0, len(cfg.PythonPath))
		for _, rel := range cfg.PythonPath {
			pyPaths = append(pyPaths, filepath.Join(bundleRoot, filepath.FromSlash(rel)))
		}
		result = append(result, "PYTHONPATH="+strings.Join(pyPaths, pathListSep))
		seen[normalizeEnvKey("PYTHONPATH", caseInsensitive)] = true
	}

	if len(cfg.Env) > 0 {
		envKeys := make([]string, 0, len(cfg.Env))
		for k := range cfg.Env {
			envKeys = append(envKeys, k)
		}
		sort.Strings(envKeys)
		for _, k := range envKeys {
			normKey := normalizeEnvKey(k, caseInsensitive)
			if _, owned := launcherOwned[normKey]; owned {
				continue
			}
			if !seen[normKey] {
				expanded := strings.ReplaceAll(cfg.Env[k], "${BUNDLE_ROOT}", bundleRoot)
				result = append(result, k+"="+expanded)
				seen[normKey] = true
			}
		}
	}

	defaults := [3][2]string{
		{"SSL_CERT_FILE", resolveDefaultSSLCertFile(cfg, bundleRoot, systemCABundles)},
		{extKey, resolveDefaultExtensionDir(cfg, bundleRoot)},
		{"PYTHONDONTWRITEBYTECODE", "1"},
	}
	for _, pair := range defaults {
		normKey := normalizeEnvKey(pair[0], caseInsensitive)
		if !seen[normKey] && pair[1] != "" {
			result = append(result, pair[0]+"="+pair[1])
		}
	}

	result = append(
		result,
		modeKey+"=onefile",
		hashKey+"="+hexHash,
		baseKey+"="+baseDir,
		dirKey+"="+bundleRoot,
		binaryKey+"="+exePath,
	)
	return result
}

func supportsSafePathFlag(pythonMinor string) bool {
	cleaned := strings.TrimSuffix(strings.TrimSpace(pythonMinor), "t")
	parts := strings.Split(cleaned, ".")
	if len(parts) < 2 {
		return true
	}
	major, err1 := strconv.Atoi(parts[0])
	minor, err2 := strconv.Atoi(parts[1])
	if err1 != nil || err2 != nil {
		return true
	}
	return major > 3 || (major == 3 && minor >= 11)
}

func buildExecCommand(cfg launchConfig, bundleRoot, pythonBin, exePath string, userArgs []string) (string, []string) {
	if cfg.ExecRelpath != "" {
		execBin := filepath.Join(bundleRoot, filepath.FromSlash(cfg.ExecRelpath))
		argv := make([]string, 0, 1+len(userArgs))
		argv = append(argv, execBin)
		argv = append(argv, userArgs...)
		return execBin, argv
	}

	argv := make([]string, 0, 6+len(userArgs))
	argv = append(argv, pythonBin)
	if supportsSafePathFlag(cfg.PythonMinor) {
		argv = append(argv, "-P")
	}
	argv = append(argv, "-s")
	if cfg.PythonScript != "" {
		argv = append(argv, filepath.Join(bundleRoot, filepath.FromSlash(cfg.PythonScript)))
	} else if cfg.EntryPoint != "" {
		modName, attrPath, _ := strings.Cut(cfg.EntryPoint, ":")
		bootstrap := fmt.Sprintf(
			"import importlib, sys\nsys.argv = sys.argv[1:]\nobj = importlib.import_module(%q)\nfor _a in %q.split('.'):\n    obj = getattr(obj, _a)\nsys.exit(obj())\n",
			modName,
			attrPath,
		)
		argv = append(argv, "-c", bootstrap, exePath)
	} else {
		argv = append(argv, "-m", cfg.PythonModule)
	}
	argv = append(argv, userArgs...)
	return pythonBin, argv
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

	baseDir, err := resolveRuntimeBase(t.Config, os.Getenv, os.UserCacheDir, os.UserHomeDir)
	if err != nil {
		return err
	}

	targetDir, err := ensureExtracted(exeFile, t, baseDir)
	if err != nil {
		return err
	}

	hexHash := hex.EncodeToString(t.SHA256[:])
	bundleRoot := filepath.Join(targetDir, t.Config.AppName)
	if t.Config.WorkingDir != "" {
		workPath := filepath.Join(bundleRoot, filepath.FromSlash(t.Config.WorkingDir))
		if err := os.Chdir(workPath); err != nil {
			return fmt.Errorf("change working directory %s: %w", workPath, err)
		}
	}

	pythonBin := pythonBinaryPath(t.Config, targetDir)
	var userArgs []string
	if len(os.Args) > 1 {
		userArgs = os.Args[1:]
	}
	execBin, argv := buildExecCommand(t.Config, bundleRoot, pythonBin, exePath, userArgs)
	env := buildPythonEnvForOS(t.Config, os.Environ(), targetDir, baseDir, hexHash, exePath, runtime.GOOS == "windows")
	return execProcess(execBin, argv, env)
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintf(os.Stderr, "vacpack launcher error: %v\n", err)
		os.Exit(1)
	}
}
