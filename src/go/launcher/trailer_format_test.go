package main

import (
	"bytes"
	"encoding/binary"
	"math"
	"testing"
)

func buildMachO64WithPayload(t *testing.T, sectionPayload []byte) []byte {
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
	_ = binary.Write(&buf, binary.LittleEndian, uint32(mhMagic64))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(cpuTypeArm))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(mhExecute))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(1))
	_ = binary.Write(&buf, binary.LittleEndian, cmdSize)
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))

	_ = binary.Write(&buf, binary.LittleEndian, uint32(lcSegment64))
	_ = binary.Write(&buf, binary.LittleEndian, cmdSize)
	var segName [16]byte
	copy(segName[:], vacpackSegName)
	buf.Write(segName[:])
	_ = binary.Write(&buf, binary.LittleEndian, uint64(0x100000000))
	_ = binary.Write(&buf, binary.LittleEndian, uint64(len(sectionPayload)))
	_ = binary.Write(&buf, binary.LittleEndian, uint64(sectionOffset))
	_ = binary.Write(&buf, binary.LittleEndian, uint64(len(sectionPayload)))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(1))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(1))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(1))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))

	var secName [16]byte
	copy(secName[:], vacpackSecName)
	buf.Write(secName[:])
	buf.Write(segName[:])
	_ = binary.Write(&buf, binary.LittleEndian, uint64(0x100000000))
	_ = binary.Write(&buf, binary.LittleEndian, uint64(len(sectionPayload)))
	_ = binary.Write(&buf, binary.LittleEndian, sectionOffset)
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(0))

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
