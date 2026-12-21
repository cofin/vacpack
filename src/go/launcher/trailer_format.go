package main

import (
	"debug/macho"
	"debug/pe"
	"encoding/binary"
	"fmt"
	"io"
)

const (
	machoMagic64     = 0xFEEDFACF
	machoCigam64     = 0xCFFAEDFE
	vacpackSegName   = "__VACPACK"
	vacpackSecName   = "__payload"
	peMaxCertPadding = 7
)

func locateMachOBounds(r io.ReaderAt, fileSize int64) (int64, int64, error) {
	f, err := macho.NewFile(r)
	if err != nil {
		return 0, 0, fmt.Errorf("parse Mach-O binary: %w", err)
	}
	defer f.Close()

	for _, sec := range f.Sections {
		if sec.Seg == vacpackSegName && sec.Name == vacpackSecName {
			start := uint64(sec.Offset)
			size := sec.Size
			if size == 0 || start > uint64(fileSize) || size > uint64(fileSize)-start {
				return 0, 0, fmt.Errorf("Mach-O %s/%s section exceeds file bounds", vacpackSegName, vacpackSecName)
			}
			return int64(start), int64(start + size), nil
		}
	}
	return 0, 0, fmt.Errorf("missing Mach-O %s/%s payload section", vacpackSegName, vacpackSecName)
}

func locatePEBounds(r io.ReaderAt, fileSize int64) (int64, int64, error) {
	f, err := pe.NewFile(r)
	if err != nil {
		return 0, fileSize, nil
	}
	defer f.Close()

	oh64, ok := f.OptionalHeader.(*pe.OptionalHeader64)
	if !ok || oh64.NumberOfRvaAndSizes <= pe.IMAGE_DIRECTORY_ENTRY_SECURITY {
		return 0, fileSize, nil
	}
	secDir := oh64.DataDirectory[pe.IMAGE_DIRECTORY_ENTRY_SECURITY]
	if secDir.VirtualAddress == 0 || secDir.Size == 0 {
		return 0, fileSize, nil
	}

	certOffset := uint64(secDir.VirtualAddress)
	certSize := uint64(secDir.Size)
	if certOffset > uint64(fileSize) || certSize > uint64(fileSize)-certOffset {
		return 0, 0, fmt.Errorf("PE Authenticode directory exceeds file bounds")
	}

	for pad := int64(0); pad <= peMaxCertPadding; pad++ {
		if int64(certOffset) < pad+trailerSize {
			break
		}
		candidateEnd := int64(certOffset) - pad
		if pad > 0 {
			padBuf := make([]byte, pad)
			if _, err := r.ReadAt(padBuf, candidateEnd); err != nil {
				return 0, 0, fmt.Errorf("read PE certificate padding: %w", err)
			}
			allZero := true
			for _, b := range padBuf {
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
	if prefix[0] == 'M' && prefix[1] == 'Z' {
		return locatePEBounds(r, fileSize)
	}
	return 0, fileSize, nil
}
