package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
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
	cfgBytes, err := json.Marshal(cfg)
	if err != nil {
		t.Fatalf("marshal config: %v", err)
	}
	payload := []byte("pe-payload-archive")
	sum := sha256.Sum256(payload)
	sum[31] = 0x00

	var block bytes.Buffer
	block.Write(payload)
	block.Write(cfgBytes)
	var lenBuf [configLenSize]byte
	binary.LittleEndian.PutUint32(lenBuf[:], uint32(len(cfgBytes)))
	block.Write(lenBuf[:])
	var tr [trailerSize]byte
	copy(tr[0:8], trailerMagic)
	binary.LittleEndian.PutUint64(tr[8:16], uint64(len(payload)))
	copy(tr[16:48], sum[:])
	block.Write(tr[:])

	for _, padLen := range []int{0, 1, 3, 7} {
		peBytes := buildPE64WithTrailerAndCert(t, block.Bytes(), padLen, []byte("FAKE-PKCS7-CERT-BLOB"))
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
