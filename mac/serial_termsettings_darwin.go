//
// Copyright 2014-2017 Cristian Maglie. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.
//
// Changed for EasyRIG: without cgo, so that Pat can be built for macOS on any computer.

//go:build darwin

package serial

import (
	"runtime"
	"unsafe"

	"golang.org/x/sys/unix"
)

// IOSSIOSPEED from <IOKit/serial/ioss.h>: _IOW('T', 2, speed_t), and speed_t has 8 bytes.
const ioSSIOSPEED = 0x80085402

func (p *Port) retrieveTermSettings() (*settings, error) {
	s := &settings{termios: new(unix.Termios), specificBaudrate: 0}

	var err error
	if s.termios, err = unix.IoctlGetTermios(p.internal.handle, unix.TIOCGETA); err != nil {
		return nil, newPortOSError(err)
	}
	s.specificBaudrate = int(s.termios.Ispeed)

	return s, nil
}

func (p *Port) applyTermSettings(s *settings) error {
	if err := unix.IoctlSetTermios(p.internal.handle, unix.TIOCSETA, s.termios); err != nil {
		return newPortOSError(err)
	}

	speed := newSpeed(s.specificBaudrate)
	err := unix.IoctlSetInt(p.internal.handle, ioSSIOSPEED, int(uintptr(unsafe.Pointer(speed))))
	runtime.KeepAlive(speed)
	if err != nil {
		return newPortOSError(err)
	}

	return nil
}

// newSpeed puts the value on the heap, where it does not move.
//
//go:noinline
func newSpeed(value int) *uint64 {
	speed := new(uint64)
	*speed = uint64(value)
	return speed
}
