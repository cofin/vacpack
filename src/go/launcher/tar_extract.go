package main

import (
	"archive/tar"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

var windowsReservedNames = map[string]struct{}{
	"CON":  {},
	"PRN":  {},
	"AUX":  {},
	"NUL":  {},
	"COM1": {},
	"COM2": {},
	"COM3": {},
	"COM4": {},
	"COM5": {},
	"COM6": {},
	"COM7": {},
	"COM8": {},
	"COM9": {},
	"LPT1": {},
	"LPT2": {},
	"LPT3": {},
	"LPT4": {},
	"LPT5": {},
	"LPT6": {},
	"LPT7": {},
	"LPT8": {},
	"LPT9": {},
}

func validateTarSegment(seg string) error {
	if seg == "" || seg == "." {
		return nil
	}
	if seg == ".." {
		return fmt.Errorf("refusing traversal tar segment %q", seg)
	}
	if strings.ContainsRune(seg, ':') {
		return fmt.Errorf("refusing drive-letter or colon tar segment %q", seg)
	}
	if strings.HasSuffix(seg, ".") || strings.HasSuffix(seg, " ") {
		return fmt.Errorf("refusing trailing dot/space tar segment %q", seg)
	}
	stem := seg
	if dot := strings.IndexByte(stem, '.'); dot >= 0 {
		stem = stem[:dot]
	}
	stem = strings.TrimRight(stem, " ")
	if _, reserved := windowsReservedNames[strings.ToUpper(stem)]; reserved {
		return fmt.Errorf("refusing reserved Windows device name %q", seg)
	}
	return nil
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
		return "", fmt.Errorf("refusing absolute or UNC tar path %q", rawName)
	}
	trimmed := strings.TrimSuffix(rawName, "/")
	if trimmed == "." {
		return baseDir, nil
	}
	for _, seg := range strings.Split(trimmed, "/") {
		if err := validateTarSegment(seg); err != nil {
			return "", fmt.Errorf("invalid tar path %q: %w", rawName, err)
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
		if errors.Is(err, os.ErrNotExist) || isNotSymlinkOrDirErr(err) {
			return nil
		}
		return fmt.Errorf("read symlink %s: %w", symlinkPath, err)
	}
	if strings.HasPrefix(target, "/") || strings.ContainsRune(target, '\\') || strings.ContainsRune(target, ':') {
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
			if errors.Is(lstatErr, os.ErrNotExist) || isNotSymlinkOrDirErr(lstatErr) {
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
			if strings.HasPrefix(subTarget, "/") || strings.ContainsRune(subTarget, '\\') || strings.ContainsRune(subTarget, ':') {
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
			chmodErr := chmodExtractedFile(out, mode)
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
			if hdr.Linkname == "" || strings.ContainsRune(hdr.Linkname, 0) || strings.ContainsRune(hdr.Linkname, '\\') || strings.ContainsRune(hdr.Linkname, ':') || strings.HasPrefix(hdr.Linkname, "/") || filepath.IsAbs(hdr.Linkname) {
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
