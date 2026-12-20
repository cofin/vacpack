//go:build windows

package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"syscall"
	"unsafe"
)

const (
	lockfileExclusiveLock             = 0x00000002
	jobObjectExtendedLimitInformation = 9
	jobObjectLimitKillOnJobClose      = 0x00002000
	processSetQuota                   = 0x0100
	processTerminate                  = 0x0001
)

var (
	modKernel32              = syscall.NewLazyDLL("kernel32.dll")
	procLockFileEx           = modKernel32.NewProc("LockFileEx")
	procUnlockFileEx         = modKernel32.NewProc("UnlockFileEx")
	procCreateJobObjectW     = modKernel32.NewProc("CreateJobObjectW")
	procSetInfoJobObject     = modKernel32.NewProc("SetInformationJobObject")
	procAssignProcessToJob   = modKernel32.NewProc("AssignProcessToJobObject")
)

type jobObjectBasicLimitInfo struct {
	PerProcessUserTimeLimit int64
	PerJobUserTimeLimit     int64
	LimitFlags              uint32
	_                       uint32
	MinimumWorkingSetSize   uintptr
	MaximumWorkingSetSize   uintptr
	ActiveProcessLimit      uint32
	_                       uint32
	Affinity                uintptr
	PriorityClass           uint32
	SchedulingClass         uint32
}

type ioCounters struct {
	ReadOperationCount  uint64
	WriteOperationCount uint64
	OtherOperationCount uint64
	ReadTransferCount   uint64
	WriteTransferCount  uint64
	OtherTransferCount  uint64
}

type jobObjectExtendedLimitInfo struct {
	BasicLimitInformation jobObjectBasicLimitInfo
	IoInfo                ioCounters
	ProcessMemoryLimit    uintptr
	JobMemoryLimit        uintptr
	PeakProcessMemoryUsed uintptr
	PeakJobMemoryUsed     uintptr
}

func withExclusiveLock(lockPath string, fn func() error) error {
	lockFile, err := os.OpenFile(lockPath, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return fmt.Errorf("open runtime lock %s: %w", lockPath, err)
	}
	defer lockFile.Close()

	var overlapped syscall.Overlapped
	r1, _, callErr := procLockFileEx.Call(
		lockFile.Fd(),
		uintptr(lockfileExclusiveLock),
		0,
		1,
		0,
		uintptr(unsafe.Pointer(&overlapped)),
	)
	if r1 == 0 {
		return fmt.Errorf("acquire runtime lock %s: %w", lockPath, callErr)
	}
	defer func() {
		var unlockOv syscall.Overlapped
		_, _, _ = procUnlockFileEx.Call(
			lockFile.Fd(),
			0,
			1,
			0,
			uintptr(unsafe.Pointer(&unlockOv)),
		)
	}()

	return fn()
}

func attachKillOnCloseJob(pid int) (syscall.Handle, error) {
	job, _, callErr := procCreateJobObjectW.Call(0, 0)
	if job == 0 {
		return 0, fmt.Errorf("CreateJobObjectW: %w", callErr)
	}
	jobHandle := syscall.Handle(job)

	var info jobObjectExtendedLimitInfo
	info.BasicLimitInformation.LimitFlags = jobObjectLimitKillOnJobClose
	r1, _, callErr := procSetInfoJobObject.Call(
		uintptr(jobHandle),
		uintptr(jobObjectExtendedLimitInformation),
		uintptr(unsafe.Pointer(&info)),
		unsafe.Sizeof(info),
	)
	if r1 == 0 {
		_ = syscall.CloseHandle(jobHandle)
		return 0, fmt.Errorf("SetInformationJobObject: %w", callErr)
	}

	procHandle, err := syscall.OpenProcess(processSetQuota|processTerminate, false, uint32(pid))
	if err != nil {
		_ = syscall.CloseHandle(jobHandle)
		return 0, fmt.Errorf("OpenProcess(%d): %w", pid, err)
	}
	defer syscall.CloseHandle(procHandle)

	r1, _, callErr = procAssignProcessToJob.Call(uintptr(jobHandle), uintptr(procHandle))
	if r1 == 0 {
		_ = syscall.CloseHandle(jobHandle)
		return 0, fmt.Errorf("AssignProcessToJobObject: %w", callErr)
	}
	return jobHandle, nil
}

func execProcess(binary string, argv []string, env []string) error {
	var args []string
	if len(argv) > 1 {
		args = argv[1:]
	}
	cmd := exec.Command(binary, args...)
	cmd.Stdin = os.Stdin
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cmd.Env = env

	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, os.Interrupt)
	defer signal.Stop(sigCh)

	if err := cmd.Start(); err != nil {
		return fmt.Errorf("start child process %s: %w", binary, err)
	}

	jobHandle, jobErr := attachKillOnCloseJob(cmd.Process.Pid)
	if jobErr == nil {
		defer syscall.CloseHandle(jobHandle)
	}

	done := make(chan struct{})
	go func() {
		for {
			select {
			case <-done:
				return
			case sig := <-sigCh:
				if cmd.Process != nil {
					_ = cmd.Process.Signal(sig)
				}
			}
		}
	}()

	waitErr := cmd.Wait()
	close(done)
	if waitErr != nil {
		var exitErr *exec.ExitError
		if errors.As(waitErr, &exitErr) {
			os.Exit(exitErr.ExitCode())
		}
		return fmt.Errorf("wait for child process %s: %w", binary, waitErr)
	}
	return nil
}
