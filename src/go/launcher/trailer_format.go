package main

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"io"
	"runtime"
)

const (
	machoMagic64       = 0xFEEDFACF
	machoCigam64       = 0xCFFAEDFE
	fatMagic           = 0xCAFEBABE
	fatCigam           = 0xBEBAFECA
	fatMagic64         = 0xCAFEBABF
	fatCigam64         = 0xBFBAFECA
	fatHeaderSize      = 8
	fatArchSize        = 20
	fatArch64Size      = 32
	fatMaxArchs        = 44
	cpuTypeX86_64      = 0x01000007
	cpuTypeARM64       = 0x0100000C
	machoHeaderSize64  = 32
	machoMaxSizeOfCmds = 16 << 20
	machoLCSegment64   = 0x19
	machoSegCmdSize64  = 72
	machoSectionSize64 = 80
	vacpackSegName     = "__VACPACK"
	vacpackSecName     = "__payload"
	peDOSHeaderSize    = 64
	peHeaderPrefixSize = 24
	peMinOptHeader64   = 152
	peMagic64          = 0x20B
	peSecurityDirIndex = 4
	peMaxCertPadding   = 7
)

func parseFixedCString(field []byte) string {
	if idx := bytes.IndexByte(field, 0); idx >= 0 {
		return string(field[:idx])
	}
	return string(field)
}

func locateMachOBounds(r io.ReaderAt, fileSize int64) (int64, int64, error) {
	if fileSize < machoHeaderSize64 {
		return 0, 0, fmt.Errorf("parse Mach-O binary: file too small (%d bytes)", fileSize)
	}
	var hdr [machoHeaderSize64]byte
	if _, err := r.ReadAt(hdr[:], 0); err != nil {
		return 0, 0, fmt.Errorf("parse Mach-O binary: read header: %w", err)
	}

	var bo binary.ByteOrder
	switch binary.BigEndian.Uint32(hdr[0:4]) {
	case machoMagic64:
		bo = binary.BigEndian
	case machoCigam64:
		bo = binary.LittleEndian
	default:
		return 0, 0, fmt.Errorf("parse Mach-O binary: unsupported magic")
	}

	ncmds := bo.Uint32(hdr[16:20])
	sizeofcmds := uint64(bo.Uint32(hdr[20:24]))
	if sizeofcmds > uint64(fileSize-machoHeaderSize64) || sizeofcmds > machoMaxSizeOfCmds {
		return 0, 0, fmt.Errorf("parse Mach-O binary: invalid sizeofcmds %d", sizeofcmds)
	}

	cmds := make([]byte, sizeofcmds)
	if sizeofcmds > 0 {
		if _, err := r.ReadAt(cmds, machoHeaderSize64); err != nil {
			return 0, 0, fmt.Errorf("parse Mach-O binary: read load commands: %w", err)
		}
	}

	var pos uint64
	for i := uint32(0); i < ncmds; i++ {
		if sizeofcmds-pos < 8 {
			return 0, 0, fmt.Errorf("parse Mach-O binary: truncated load command header")
		}
		cmd := bo.Uint32(cmds[pos : pos+4])
		cmdsize := uint64(bo.Uint32(cmds[pos+4 : pos+8]))
		if cmdsize < 8 || cmdsize > sizeofcmds-pos {
			return 0, 0, fmt.Errorf("parse Mach-O binary: invalid load command size %d", cmdsize)
		}
		if cmd == machoLCSegment64 {
			if cmdsize < machoSegCmdSize64 {
				return 0, 0, fmt.Errorf("parse Mach-O binary: truncated LC_SEGMENT_64 command")
			}
			nsects := uint64(bo.Uint32(cmds[pos+64 : pos+68]))
			if nsects > (cmdsize-machoSegCmdSize64)/machoSectionSize64 {
				return 0, 0, fmt.Errorf("parse Mach-O binary: section count %d exceeds segment command", nsects)
			}
			if parseFixedCString(cmds[pos+8:pos+24]) != vacpackSegName {
				pos += cmdsize
				continue
			}
			for s := uint64(0); s < nsects; s++ {
				secPos := pos + machoSegCmdSize64 + s*machoSectionSize64
				secName := parseFixedCString(cmds[secPos : secPos+16])
				secSegName := parseFixedCString(cmds[secPos+16 : secPos+32])
				if secSegName == vacpackSegName && secName == vacpackSecName {
					size := bo.Uint64(cmds[secPos+40 : secPos+48])
					start := uint64(bo.Uint32(cmds[secPos+48 : secPos+52]))
					if size == 0 || start > uint64(fileSize) || size > uint64(fileSize)-start {
						return 0, 0, fmt.Errorf("Mach-O %s/%s section exceeds file bounds", vacpackSegName, vacpackSecName)
					}
					return int64(start), int64(start + size), nil
				}
			}
		}
		pos += cmdsize
	}
	return 0, 0, fmt.Errorf("missing Mach-O %s/%s payload section", vacpackSegName, vacpackSecName)
}

func locatePEBounds(r io.ReaderAt, fileSize int64) (int64, int64, error) {
	if fileSize < peDOSHeaderSize {
		return 0, fileSize, nil
	}
	var dos [peDOSHeaderSize]byte
	if _, err := r.ReadAt(dos[:], 0); err != nil {
		return 0, fileSize, nil
	}
	if dos[0] != 'M' || dos[1] != 'Z' {
		return 0, fileSize, nil
	}

	peOffset := uint64(binary.LittleEndian.Uint32(dos[60:64]))
	if peOffset > uint64(fileSize) || uint64(fileSize)-peOffset < peHeaderPrefixSize {
		return 0, fileSize, nil
	}
	var peHdr [peHeaderPrefixSize]byte
	if _, err := r.ReadAt(peHdr[:], int64(peOffset)); err != nil {
		return 0, fileSize, nil
	}
	if string(peHdr[0:4]) != "PE\x00\x00" {
		return 0, fileSize, nil
	}

	sizeOfOptHeader := uint64(binary.LittleEndian.Uint16(peHdr[20:22]))
	optOffset := peOffset + peHeaderPrefixSize
	if sizeOfOptHeader < peMinOptHeader64 || uint64(fileSize)-optOffset < sizeOfOptHeader {
		return 0, fileSize, nil
	}

	var opt [peMinOptHeader64]byte
	if _, err := r.ReadAt(opt[:], int64(optOffset)); err != nil {
		return 0, fileSize, nil
	}
	if binary.LittleEndian.Uint16(opt[0:2]) != peMagic64 {
		return 0, fileSize, nil
	}
	numDataDirs := binary.LittleEndian.Uint32(opt[108:112])
	if numDataDirs <= peSecurityDirIndex {
		return 0, fileSize, nil
	}

	secDirOffset := 112 + peSecurityDirIndex*8
	certOffset := uint64(binary.LittleEndian.Uint32(opt[secDirOffset : secDirOffset+4]))
	certSize := uint64(binary.LittleEndian.Uint32(opt[secDirOffset+4 : secDirOffset+8]))
	if certOffset == 0 || certSize == 0 {
		return 0, fileSize, nil
	}
	if certOffset > uint64(fileSize) || certSize > uint64(fileSize)-certOffset {
		return 0, 0, fmt.Errorf("PE Authenticode directory exceeds file bounds")
	}

	var padBuf [peMaxCertPadding]byte
	for pad := int64(0); pad <= peMaxCertPadding; pad++ {
		if int64(certOffset) < pad+trailerSize {
			break
		}
		candidateEnd := int64(certOffset) - pad
		if pad > 0 {
			slice := padBuf[:pad]
			if _, err := r.ReadAt(slice, candidateEnd); err != nil {
				return 0, 0, fmt.Errorf("read PE certificate padding: %w", err)
			}
			allZero := true
			for _, b := range slice {
				if b != 0 {
					allZero = false
					break
				}
			}
			if !allZero {
				continue
			}
		}
		var magicBuf [8]byte
		if _, err := r.ReadAt(magicBuf[:], candidateEnd-trailerSize); err != nil {
			return 0, 0, fmt.Errorf("probe PE trailer magic: %w", err)
		}
		if string(magicBuf[:]) == trailerMagic {
			return 0, candidateEnd, nil
		}
	}
	return 0, int64(certOffset), nil
}

func cpuTypeForGoArch(goArch string) (uint32, bool) {
	switch goArch {
	case "arm64":
		return cpuTypeARM64, true
	case "amd64":
		return cpuTypeX86_64, true
	default:
		return 0, false
	}
}

func locateFatMachOBounds(r io.ReaderAt, fileSize int64, goArch string) (int64, int64, error) {
	if fileSize < fatHeaderSize {
		return 0, 0, fmt.Errorf("parse FAT Mach-O binary: file too small (%d bytes)", fileSize)
	}
	var hdr [fatHeaderSize]byte
	if _, err := r.ReadAt(hdr[:], 0); err != nil {
		return 0, 0, fmt.Errorf("parse FAT Mach-O binary: read header: %w", err)
	}

	var bo binary.ByteOrder
	isFat64 := false
	switch binary.BigEndian.Uint32(hdr[0:4]) {
	case fatMagic:
		bo = binary.BigEndian
	case fatCigam:
		bo = binary.LittleEndian
	case fatMagic64:
		bo = binary.BigEndian
		isFat64 = true
	case fatCigam64:
		bo = binary.LittleEndian
		isFat64 = true
	default:
		return 0, 0, fmt.Errorf("parse FAT Mach-O binary: unsupported magic")
	}

	nfat := uint64(bo.Uint32(hdr[4:8]))
	if nfat == 0 || nfat > fatMaxArchs {
		return 0, 0, fmt.Errorf("parse FAT Mach-O binary: invalid architecture count %d", nfat)
	}
	entrySize := uint64(fatArchSize)
	if isFat64 {
		entrySize = fatArch64Size
	}
	tableSize := nfat * entrySize
	tableEnd := uint64(fatHeaderSize) + tableSize
	if tableEnd > uint64(fileSize) {
		return 0, 0, fmt.Errorf("parse FAT Mach-O binary: truncated architecture table")
	}

	table := make([]byte, tableSize)
	if _, err := r.ReadAt(table, fatHeaderSize); err != nil {
		return 0, 0, fmt.Errorf("parse FAT Mach-O binary: read architecture table: %w", err)
	}

	wantCPU, ok := cpuTypeForGoArch(goArch)
	if !ok {
		return 0, 0, fmt.Errorf("parse FAT Mach-O binary: unsupported host architecture %q", goArch)
	}

	for i := uint64(0); i < nfat; i++ {
		base := i * entrySize
		cpuType := bo.Uint32(table[base : base+4])
		var offset, size uint64
		if isFat64 {
			offset = bo.Uint64(table[base+8 : base+16])
			size = bo.Uint64(table[base+16 : base+24])
		} else {
			offset = uint64(bo.Uint32(table[base+8 : base+12]))
			size = uint64(bo.Uint32(table[base+12 : base+16]))
		}
		if offset < tableEnd || size == 0 || offset > uint64(fileSize) || size > uint64(fileSize)-offset {
			return 0, 0, fmt.Errorf("parse FAT Mach-O binary: slice %d exceeds file bounds", i)
		}
		if cpuType == wantCPU {
			section := io.NewSectionReader(r, int64(offset), int64(size))
			relStart, relEnd, err := locateMachOBounds(section, int64(size))
			if err != nil {
				return 0, 0, fmt.Errorf("parse FAT Mach-O %s slice: %w", goArch, err)
			}
			return int64(offset) + relStart, int64(offset) + relEnd, nil
		}
	}
	return 0, 0, fmt.Errorf("FAT Mach-O binary missing %s architecture slice", goArch)
}

func locateTrailerBounds(r io.ReaderAt, fileSize int64) (int64, int64, error) {
	if fileSize < 4 {
		return 0, fileSize, nil
	}
	var prefix [4]byte
	if _, err := r.ReadAt(prefix[:], 0); err != nil {
		return 0, 0, fmt.Errorf("read binary header: %w", err)
	}
	beMagic := binary.BigEndian.Uint32(prefix[:])
	if beMagic == machoMagic64 || beMagic == machoCigam64 {
		return locateMachOBounds(r, fileSize)
	}
	if beMagic == fatMagic || beMagic == fatCigam || beMagic == fatMagic64 || beMagic == fatCigam64 {
		return locateFatMachOBounds(r, fileSize, runtime.GOARCH)
	}
	if prefix[0] == 'M' && prefix[1] == 'Z' {
		return locatePEBounds(r, fileSize)
	}
	return 0, fileSize, nil
}
