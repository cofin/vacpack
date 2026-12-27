package main

import (
	"bytes"
	"encoding/binary"
	"math"
	"runtime"
	"strings"
	"testing"
)

func buildMachO64WithPayload(t *testing.T, sectionPayload []byte) []byte {
	t.Helper()
	return buildMachO64WithOrder(t, sectionPayload, binary.LittleEndian)
}

func buildMachO64WithOrder(t *testing.T, sectionPayload []byte, bo binary.ByteOrder) []byte {
	t.Helper()
	const (
		mhMagic64   = 0xFEEDFACF
		cpuTypeArm  = 0x0100000C
		mhExecute   = 2
		lcSegment64 = 0x19
		headerSize  = 32
		segCmdSize  = 72
		secSize     = 80
	)
	cmdSize := uint32(segCmdSize + secSize)
	sectionOffset := uint32(headerSize + cmdSize)

	var buf bytes.Buffer
	_ = binary.Write(&buf, bo, uint32(mhMagic64))
	_ = binary.Write(&buf, bo, uint32(cpuTypeArm))
	_ = binary.Write(&buf, bo, uint32(0))
	_ = binary.Write(&buf, bo, uint32(mhExecute))
	_ = binary.Write(&buf, bo, uint32(1))
	_ = binary.Write(&buf, bo, cmdSize)
	_ = binary.Write(&buf, bo, uint32(0))
	_ = binary.Write(&buf, bo, uint32(0))

	_ = binary.Write(&buf, bo, uint32(lcSegment64))
	_ = binary.Write(&buf, bo, cmdSize)
	var segName [16]byte
	copy(segName[:], vacpackSegName)
	buf.Write(segName[:])
	_ = binary.Write(&buf, bo, uint64(0x100000000))
	_ = binary.Write(&buf, bo, uint64(len(sectionPayload)))
	_ = binary.Write(&buf, bo, uint64(sectionOffset))
	_ = binary.Write(&buf, bo, uint64(len(sectionPayload)))
	_ = binary.Write(&buf, bo, uint32(1))
	_ = binary.Write(&buf, bo, uint32(1))
	_ = binary.Write(&buf, bo, uint32(1))
	_ = binary.Write(&buf, bo, uint32(0))

	var secName [16]byte
	copy(secName[:], vacpackSecName)
	buf.Write(secName[:])
	buf.Write(segName[:])
	_ = binary.Write(&buf, bo, uint64(0x100000000))
	_ = binary.Write(&buf, bo, uint64(len(sectionPayload)))
	_ = binary.Write(&buf, bo, sectionOffset)
	_ = binary.Write(&buf, bo, uint32(0))
	_ = binary.Write(&buf, bo, uint32(0))
	_ = binary.Write(&buf, bo, uint32(0))
	_ = binary.Write(&buf, bo, uint32(0))
	_ = binary.Write(&buf, bo, uint32(0))
	_ = binary.Write(&buf, bo, uint32(0))
	_ = binary.Write(&buf, bo, uint32(0))

	buf.Write(sectionPayload)
	return buf.Bytes()
}

func buildPE64WithTrailerAndCert(t *testing.T, trailerBlock []byte, padLen int, certBlob []byte) []byte {
	t.Helper()
	dos := make([]byte, 64)
	dos[0], dos[1] = 'M', 'Z'
	binary.LittleEndian.PutUint32(dos[60:64], 64)

	const optHdrSize = 240
	peHeader := make([]byte, 4+20+optHdrSize)
	copy(peHeader[0:4], "PE\x00\x00")
	binary.LittleEndian.PutUint16(peHeader[4:6], 0x8664)
	binary.LittleEndian.PutUint16(peHeader[20:22], optHdrSize)
	opt := peHeader[24:]
	binary.LittleEndian.PutUint16(opt[0:2], 0x20B)
	binary.LittleEndian.PutUint32(opt[108:112], 16)

	certOffset := uint32(len(dos) + len(peHeader) + len(trailerBlock) + padLen)
	if len(certBlob) > 0 {
		secDirOff := 112 + 4*8
		binary.LittleEndian.PutUint32(opt[secDirOff:secDirOff+4], certOffset)
		binary.LittleEndian.PutUint32(opt[secDirOff+4:secDirOff+8], uint32(len(certBlob)))
	}

	var out bytes.Buffer
	out.Write(dos)
	out.Write(peHeader)
	out.Write(trailerBlock)
	if padLen > 0 {
		out.Write(make([]byte, padLen))
	}
	out.Write(certBlob)
	return out.Bytes()
}

func TestReadTrailerMachOSection(t *testing.T) {
	cfg := launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	payload := []byte("macho-payload-archive")
	bundle := buildTestBundle(t, nil, payload, cfg)
	machoBytes := buildMachO64WithPayload(t, bundle)

	got, err := readTrailer(bytes.NewReader(machoBytes), int64(len(machoBytes)))
	if err != nil {
		t.Fatalf("readTrailer Mach-O failed: %v", err)
	}
	if got.PayloadSize != uint64(len(payload)) {
		t.Fatalf("PayloadSize = %d, want %d", got.PayloadSize, len(payload))
	}
	if got.Config.AppName != "demo" {
		t.Fatalf("unexpected config: %+v", got.Config)
	}
}

func TestReadTrailerPEAuthenticodePaddingAndTrailingZeroDigest(t *testing.T) {
	cfg := launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	payload := []byte("pe-payload-archive")
	block := buildTestBundle(t, nil, payload, cfg)
	block[len(block)-1] = 0x00

	for _, padLen := range []int{0, 1, 3, 7} {
		peBytes := buildPE64WithTrailerAndCert(t, block, padLen, []byte("FAKE-PKCS7-CERT-BLOB"))
		got, err := readTrailer(bytes.NewReader(peBytes), int64(len(peBytes)))
		if err != nil {
			t.Fatalf("readTrailer PE (pad=%d) failed: %v", padLen, err)
		}
		if got.PayloadSize != uint64(len(payload)) {
			t.Fatalf("pad=%d: PayloadSize = %d, want %d", padLen, got.PayloadSize, len(payload))
		}
		if got.SHA256[31] != 0x00 {
			t.Fatalf("pad=%d: trailing zero byte of SHA256 was corrupted", padLen)
		}
	}
}

func TestReadTrailerRejectsOverflowAndOutOfBoundsContainers(t *testing.T) {
	cfg := launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	payload := []byte("payload")

	badPayloadSize := buildTestBundle(t, []byte("STUB"), payload, cfg)
	binary.LittleEndian.PutUint64(badPayloadSize[len(badPayloadSize)-trailerSize+8:], math.MaxUint64)
	if _, err := readTrailer(bytes.NewReader(badPayloadSize), int64(len(badPayloadSize))); err == nil {
		t.Fatal("expected error for uint64 overflow payload size")
	}

	badConfigSize := buildTestBundle(t, []byte("STUB"), payload, cfg)
	binary.LittleEndian.PutUint32(badConfigSize[len(badConfigSize)-trailerSize-configLenSize:], maxConfigSize+1)
	if _, err := readTrailer(bytes.NewReader(badConfigSize), int64(len(badConfigSize))); err == nil {
		t.Fatal("expected error for oversized config block")
	}

	machoBad := buildMachO64WithPayload(t, buildTestBundle(t, nil, payload, cfg))
	secSizeOff := 32 + 72 + 16 + 16 + 8
	binary.LittleEndian.PutUint64(machoBad[secSizeOff:], uint64(len(machoBad)*4))
	if _, err := readTrailer(bytes.NewReader(machoBad), int64(len(machoBad))); err == nil {
		t.Fatal("expected error for out-of-bounds Mach-O section")
	}

	block := buildTestBundle(t, nil, payload, cfg)
	peBadCert := buildPE64WithTrailerAndCert(t, block, 0, []byte("CERT"))
	secDirOff := 64 + 24 + 112 + 4*8
	binary.LittleEndian.PutUint32(peBadCert[secDirOff+4:], uint32(len(peBadCert)*4))
	if _, err := readTrailer(bytes.NewReader(peBadCert), int64(len(peBadCert))); err == nil {
		t.Fatal("expected error for out-of-bounds PE certificate table")
	}

	peShortDir := buildPE64WithTrailerAndCert(t, block, 0, nil)
	binary.LittleEndian.PutUint32(peShortDir[64+24+108:], 4)
	if _, _, err := locateTrailerBounds(bytes.NewReader(peShortDir), int64(len(peShortDir))); err != nil {
		t.Fatalf("unexpected error when PE has <=4 data directories: %v", err)
	}
	peShortWithGarbage := append(append([]byte{}, peShortDir...), []byte("GARBAGE-TRAILING-BYTES")...)
	if _, err := readTrailer(bytes.NewReader(peShortWithGarbage), int64(len(peShortWithGarbage))); err == nil {
		t.Fatal("expected trailer parse failure when PE omits security directory and has trailing garbage")
	}
}

func TestReadTrailerMachOBigEndianAndMalformedHeaders(t *testing.T) {
	cfg := launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	payload := []byte("macho-be-payload")
	bundle := buildTestBundle(t, nil, payload, cfg)

	machoBE := buildMachO64WithOrder(t, bundle, binary.BigEndian)
	got, err := readTrailer(bytes.NewReader(machoBE), int64(len(machoBE)))
	if err != nil {
		t.Fatalf("readTrailer big-endian Mach-O failed: %v", err)
	}
	if got.PayloadSize != uint64(len(payload)) {
		t.Fatalf("PayloadSize = %d, want %d", got.PayloadSize, len(payload))
	}

	shortHdr := make([]byte, 16)
	binary.LittleEndian.PutUint32(shortHdr[0:4], machoMagic64)
	if _, _, err := locateTrailerBounds(bytes.NewReader(shortHdr), int64(len(shortHdr))); err == nil {
		t.Fatal("expected error for Mach-O shorter than 32-byte header")
	}

	sizeofCmdsPastEOF := append([]byte{}, buildMachO64WithPayload(t, bundle)...)
	binary.LittleEndian.PutUint32(sizeofCmdsPastEOF[20:24], uint32(len(sizeofCmdsPastEOF)))
	if _, _, err := locateTrailerBounds(bytes.NewReader(sizeofCmdsPastEOF), int64(len(sizeofCmdsPastEOF))); err == nil || !strings.Contains(err.Error(), "invalid sizeofcmds") {
		t.Fatalf("expected invalid sizeofcmds error for sizeofcmds > fileSize-32, got %v", err)
	}

	sizeofCmdsTooBig := make([]byte, 32)
	binary.LittleEndian.PutUint32(sizeofCmdsTooBig[0:4], machoMagic64)
	binary.LittleEndian.PutUint32(sizeofCmdsTooBig[20:24], machoMaxSizeOfCmds+1)
	if _, _, err := locateTrailerBounds(bytes.NewReader(sizeofCmdsTooBig), machoMaxSizeOfCmds+64); err == nil || !strings.Contains(err.Error(), "invalid sizeofcmds") {
		t.Fatalf("expected invalid sizeofcmds error for sizeofcmds > 16 MiB, got %v", err)
	}

	cmdSizeSmall := append([]byte{}, buildMachO64WithPayload(t, bundle)...)
	binary.LittleEndian.PutUint32(cmdSizeSmall[32+4:32+8], 4)
	if _, _, err := locateTrailerBounds(bytes.NewReader(cmdSizeSmall), int64(len(cmdSizeSmall))); err == nil {
		t.Fatal("expected error for cmdsize < 8")
	}

	cmdSizePastBuf := append([]byte{}, buildMachO64WithPayload(t, bundle)...)
	binary.LittleEndian.PutUint32(cmdSizePastBuf[32+4:32+8], 200)
	if _, _, err := locateTrailerBounds(bytes.NewReader(cmdSizePastBuf), int64(len(cmdSizePastBuf))); err == nil {
		t.Fatal("expected error for cmdsize exceeding sizeofcmds")
	}

	badNsects := append([]byte{}, buildMachO64WithPayload(t, bundle)...)
	binary.LittleEndian.PutUint32(badNsects[32+64:32+68], math.MaxUint32)
	if _, _, err := locateTrailerBounds(bytes.NewReader(badNsects), int64(len(badNsects))); err == nil {
		t.Fatal("expected error for overflowing nsects")
	}

	overflowOffset := append([]byte{}, buildMachO64WithPayload(t, bundle)...)
	secOffField := 32 + 72 + 16 + 16 + 16
	binary.LittleEndian.PutUint32(overflowOffset[secOffField:secOffField+4], math.MaxUint32)
	if _, _, err := locateTrailerBounds(bytes.NewReader(overflowOffset), int64(len(overflowOffset))); err == nil {
		t.Fatal("expected error for overflowing section offset+size")
	}

	overflowSize := append([]byte{}, buildMachO64WithPayload(t, bundle)...)
	secSizeField := 32 + 72 + 40
	binary.LittleEndian.PutUint64(overflowSize[secSizeField:secSizeField+8], math.MaxUint64)
	if _, _, err := locateTrailerBounds(bytes.NewReader(overflowSize), int64(len(overflowSize))); err == nil {
		t.Fatal("expected error for uint64 wrap on section offset+size")
	}

	spoofedSeg := append([]byte{}, buildMachO64WithPayload(t, bundle)...)
	copy(spoofedSeg[32+8:32+24], make([]byte, 16))
	copy(spoofedSeg[32+8:32+24], "__DATA")
	if _, _, err := locateTrailerBounds(bytes.NewReader(spoofedSeg), int64(len(spoofedSeg))); err == nil {
		t.Fatal("expected error when enclosing LC_SEGMENT_64 segname is not __VACPACK")
	}
}

func TestLocatePEBoundsMalformedHeaders(t *testing.T) {
	cfg := launchConfig{AppName: "demo", PythonModule: "demo.cli", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	block := buildTestBundle(t, nil, []byte("payload"), cfg)
	base := buildPE64WithTrailerAndCert(t, block, 0, []byte("CERT"))

	checkFallback := func(name string, data []byte) {
		t.Helper()
		start, end, err := locateTrailerBounds(bytes.NewReader(data), int64(len(data)))
		if err != nil {
			t.Fatalf("%s: expected fallback without error, got %v", name, err)
		}
		if start != 0 || end != int64(len(data)) {
			t.Fatalf("%s: got (%d, %d), want (0, %d)", name, start, end, len(data))
		}
	}

	badELfanew := append([]byte{}, base...)
	binary.LittleEndian.PutUint32(badELfanew[60:64], math.MaxUint32)
	checkFallback("bad e_lfanew", badELfanew)

	badPESig := append([]byte{}, base...)
	copy(badPESig[64:68], "BAD!")
	checkFallback("bad PE signature", badPESig)

	shortOpt := append([]byte{}, base...)
	binary.LittleEndian.PutUint16(shortOpt[64+20:64+22], peMinOptHeader64-1)
	checkFallback("short SizeOfOptionalHeader", shortOpt)

	pe32 := append([]byte{}, base...)
	binary.LittleEndian.PutUint16(pe32[64+24:64+26], 0x10B)
	checkFallback("non-PE32+ magic", pe32)

	fewDirs := append([]byte{}, base...)
	binary.LittleEndian.PutUint32(fewDirs[64+24+108:64+24+112], 4)
	checkFallback("NumberOfRvaAndSizes <= 4", fewDirs)

	overflowSecDir := append([]byte{}, base...)
	secDirOff := 64 + 24 + 112 + 4*8
	binary.LittleEndian.PutUint32(overflowSecDir[secDirOff:secDirOff+4], math.MaxUint32)
	binary.LittleEndian.PutUint32(overflowSecDir[secDirOff+4:secDirOff+8], 16)
	if _, _, err := locateTrailerBounds(bytes.NewReader(overflowSecDir), int64(len(overflowSecDir))); err == nil {
		t.Fatal("expected error for overflowing PE security directory")
	}
}

func buildFatMachO(t *testing.T, magic uint32, entries []struct {
	cpuType uint32
	data    []byte
}) []byte {
	t.Helper()
	var bo binary.ByteOrder = binary.BigEndian
	isFat64 := magic == fatMagic64 || magic == fatCigam64
	if magic == fatCigam || magic == fatCigam64 {
		bo = binary.LittleEndian
	}
	entrySize := fatArchSize
	if isFat64 {
		entrySize = fatArch64Size
	}
	cursor := fatHeaderSize + len(entries)*entrySize
	offsets := make([]int, len(entries))
	for i, e := range entries {
		offsets[i] = cursor
		cursor += len(e.data)
	}
	var buf bytes.Buffer
	_ = binary.Write(&buf, binary.BigEndian, magic)
	_ = binary.Write(&buf, bo, uint32(len(entries)))
	for i, e := range entries {
		if isFat64 {
			_ = binary.Write(&buf, bo, e.cpuType)
			_ = binary.Write(&buf, bo, uint32(0))
			_ = binary.Write(&buf, bo, uint64(offsets[i]))
			_ = binary.Write(&buf, bo, uint64(len(e.data)))
			_ = binary.Write(&buf, bo, uint32(14))
			_ = binary.Write(&buf, bo, uint32(0))
		} else {
			_ = binary.Write(&buf, bo, e.cpuType)
			_ = binary.Write(&buf, bo, uint32(0))
			_ = binary.Write(&buf, bo, uint32(offsets[i]))
			_ = binary.Write(&buf, bo, uint32(len(e.data)))
			_ = binary.Write(&buf, bo, uint32(14))
		}
	}
	for _, e := range entries {
		buf.Write(e.data)
	}
	return buf.Bytes()
}

func TestLocateFatMachOBoundsAndReadTrailer(t *testing.T) {
	armCfg := launchConfig{AppName: "demo-arm", PythonModule: "demo.arm", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	x64Cfg := launchConfig{AppName: "demo-x64", PythonModule: "demo.x64", PythonMinor: "3.13", EnvPrefix: "DEMO"}
	armPayload := []byte("arm64-payload-bytes")
	x64Payload := []byte("x86_64-payload-bytes-longer")
	armSlice := buildMachO64WithPayload(t, buildTestBundle(t, nil, armPayload, armCfg))
	x64Slice := buildMachO64WithPayload(t, buildTestBundle(t, nil, x64Payload, x64Cfg))
	binary.LittleEndian.PutUint32(x64Slice[4:8], cpuTypeX86_64)

	slices := []struct {
		cpuType uint32
		data    []byte
	}{
		{cpuType: cpuTypeARM64, data: armSlice},
		{cpuType: cpuTypeX86_64, data: x64Slice},
	}
	for _, magic := range []uint32{fatMagic, fatCigam, fatMagic64, fatCigam64} {
		fat := buildFatMachO(t, magic, slices)
		for _, tc := range []struct {
			goArch  string
			wantLen int
			wantApp string
		}{
			{goArch: "arm64", wantLen: len(armPayload), wantApp: "demo-arm"},
			{goArch: "amd64", wantLen: len(x64Payload), wantApp: "demo-x64"},
		} {
			start, end, err := locateFatMachOBounds(bytes.NewReader(fat), int64(len(fat)), tc.goArch)
			if err != nil {
				t.Fatalf("magic=0x%x arch=%s: %v", magic, tc.goArch, err)
			}
			sec := fat[start:end]
			got, err := readTrailer(bytes.NewReader(sec), int64(len(sec)))
			if err != nil {
				t.Fatalf("magic=0x%x arch=%s readTrailer: %v", magic, tc.goArch, err)
			}
			if got.PayloadSize != uint64(tc.wantLen) || got.Config.AppName != tc.wantApp {
				t.Fatalf("magic=0x%x arch=%s: got size=%d app=%s", magic, tc.goArch, got.PayloadSize, got.Config.AppName)
			}
		}
		if _, _, err := locateFatMachOBounds(bytes.NewReader(fat), int64(len(fat)), "riscv64"); err == nil {
			t.Fatalf("magic=0x%x: expected error for unsupported host arch", magic)
		}
	}

	fatHost := buildFatMachO(t, fatMagic, slices)
	gotHost, err := readTrailer(bytes.NewReader(fatHost), int64(len(fatHost)))
	if err != nil {
		t.Fatalf("readTrailer on FAT for host %s failed: %v", runtime.GOARCH, err)
	}
	if runtime.GOARCH == "arm64" && gotHost.Config.AppName != "demo-arm" {
		t.Fatalf("expected demo-arm on arm64, got %s", gotHost.Config.AppName)
	}
	if runtime.GOARCH == "amd64" && gotHost.Config.AppName != "demo-x64" {
		t.Fatalf("expected demo-x64 on amd64, got %s", gotHost.Config.AppName)
	}

	onlyArm := buildFatMachO(t, fatMagic, slices[:1])
	if _, _, err := locateFatMachOBounds(bytes.NewReader(onlyArm), int64(len(onlyArm)), "amd64"); err == nil || !strings.Contains(err.Error(), "missing amd64") {
		t.Fatalf("expected missing amd64 slice error, got %v", err)
	}

	badZero := make([]byte, 8)
	binary.BigEndian.PutUint32(badZero[0:4], fatMagic)
	if _, _, err := locateFatMachOBounds(bytes.NewReader(badZero), 8, "arm64"); err == nil {
		t.Fatal("expected error for nfat == 0")
	}

	badTooMany := make([]byte, 8)
	binary.BigEndian.PutUint32(badTooMany[0:4], fatMagic)
	binary.BigEndian.PutUint32(badTooMany[4:8], fatMaxArchs+1)
	if _, _, err := locateFatMachOBounds(bytes.NewReader(badTooMany), 8, "arm64"); err == nil {
		t.Fatal("expected error for nfat > fatMaxArchs")
	}

	overlapHdr := append([]byte{}, onlyArm...)
	binary.BigEndian.PutUint32(overlapHdr[16:20], 4)
	if _, _, err := locateFatMachOBounds(bytes.NewReader(overlapHdr), int64(len(overlapHdr)), "arm64"); err == nil {
		t.Fatal("expected error for slice overlapping FAT header")
	}

	overflow64 := buildFatMachO(t, fatMagic64, slices[:1])
	binary.BigEndian.PutUint64(overflow64[16:24], math.MaxUint64-4)
	binary.BigEndian.PutUint64(overflow64[24:32], 16)
	if _, _, err := locateFatMachOBounds(bytes.NewReader(overflow64), int64(len(overflow64)), "arm64"); err == nil {
		t.Fatal("expected error for overflowing FAT64 slice offset")
	}

	overflowSize64 := buildFatMachO(t, fatMagic64, slices[:1])
	binary.BigEndian.PutUint64(overflowSize64[24:32], math.MaxUint64)
	if _, _, err := locateFatMachOBounds(bytes.NewReader(overflowSize64), int64(len(overflowSize64)), "arm64"); err == nil {
		t.Fatal("expected error for overflowing FAT64 slice size")
	}
}
