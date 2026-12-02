"""Run the native shader finalizer in an isolated Cortex-A15 QEMU process."""
import atexit
from pathlib import Path
import socket
import struct
import subprocess
import time

UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3 = range(4)
UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC = 13, 14, 15


class QemuArm:
    def __init__(self, exe):
        exe = Path(exe).resolve(strict=True)
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            port = reserve.getsockname()[1]
        self.proc = subprocess.Popen(
            [str(exe), '-M', 'virt', '-cpu', 'cortex-a15', '-m', '1G',
             '-nodefaults', '-display', 'none', '-S', '-gdb', f'tcp:127.0.0.1:{port}'],
            cwd=exe.parent, stdout=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        atexit.register(self.close)
        for _ in range(80):
            try:
                self.sock = socket.create_connection(('127.0.0.1', port), timeout=1)
                break
            except OSError:
                if self.proc.poll() is not None:
                    raise RuntimeError(f'QEMU exited with {self.proc.returncode}')
                time.sleep(.05)
        else:
            raise RuntimeError('QEMU debugger did not start')
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(12)
        self.stream = self.sock.makefile('rb')
        self.hooks = {}
        self.packet('qSupported:multiprocess+;xmlRegisters=arm')
        self.packet('qXfer:features:read:target.xml:0,fff')
        self.packet('?')
        # Enable CP10/CP11, VFP, and an addressable exception-vector page.
        code = (0xe3a0060f, 0xee010f50, 0xf57ff06f, 0xe3a00101,
                0xeee80a10, 0xe59f0008, 0xee0c0f10, 0xf57ff06f,
                0xe1a00000, 0x40001000)
        self.mem_write(0x40002000, struct.pack('<10I', *code))
        self.emu_start(0x40002000, 0x40002020)
        for offset in range(4, 32, 4):
            self.breakpoint(0x40001000 + offset, True)

    def close(self):
        if hasattr(self, 'stream'):
            self.stream.close()
            self.sock.close()
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=5)

    def packet(self, command):
        data = command.encode('ascii')
        self.sock.sendall(b'$' + data + f'#{sum(data) & 255:02x}'.encode())
        while True:
            flag = self.stream.read(1)
            if flag == b'$':
                break
            if not flag or flag == b'-':
                raise RuntimeError(f'QEMU GDB transport rejected {command[:32]}')
        result = bytearray()
        while (byte := self.stream.read(1)) != b'#':
            if not byte:
                raise RuntimeError('Incomplete QEMU reply')
            result.extend(byte)
        expected = int(self.stream.read(2), 16)
        if expected != sum(result) & 255:
            self.sock.sendall(b'-')
            raise RuntimeError('QEMU reply checksum mismatch')
        self.sock.sendall(b'+')
        if result.startswith(b'E'):
            raise RuntimeError(f'QEMU GDB: {command[:48]} returned {result!r}')
        return result.decode('ascii')

    def mem_map(self, address, size):
        if not 0x40000000 <= address <= address + size <= 0x80000000:
            raise ValueError('Address outside guest RAM')

    def mem_write(self, address, data):
        for offset in range(0, len(data), 0x800):
            chunk = data[offset:offset + 0x800]
            if self.packet(f'M{address + offset:x},{len(chunk):x}:{chunk.hex()}') != 'OK':
                raise RuntimeError('QEMU memory write failed')

    def mem_read(self, address, size):
        chunks = []
        for offset in range(0, size, 0x800):
            count = min(0x800, size - offset)
            chunk = bytes.fromhex(self.packet(f'm{address + offset:x},{count:x}'))
            if len(chunk) != count:
                raise RuntimeError('QEMU memory read failed')
            chunks.append(chunk)
        return b''.join(chunks)

    def reg_write(self, reg, value):
        if self.packet(f'P{reg:x}={struct.pack("<I", value).hex()}') != 'OK':
            raise RuntimeError(f'QEMU register write failed for r{reg}')

    def reg_read(self, reg):
        return struct.unpack('<I', bytes.fromhex(self.packet(f'p{reg:x}')))[0]

    def breakpoint(self, address, add):
        if self.packet(f'{"Z" if add else "z"}0,{address:x},4') != 'OK':
            raise RuntimeError(f'QEMU breakpoint failed at {address:#x}')

    def hook_code(self, address, callback):
        self.hooks[address] = callback
        self.breakpoint(address, True)

    def emu_start(self, begin, end, count=None):
        self.breakpoint(end, True)
        self.reg_write(UC_ARM_REG_PC, begin)
        # QEMU is bounded by a socket timeout per resume and a callback budget.
        for _ in range(20000):
            signal = self.packet('c')
            pc = self.reg_read(UC_ARM_REG_PC)
            if pc == end:
                self.breakpoint(end, False)
                return
            if pc not in self.hooks:
                lr = self.reg_read(UC_ARM_REG_LR)
                raise RuntimeError(f'Unexpected QEMU stop {signal} at {pc:#x}, lr={lr:#x}')
            self.hooks[pc](self, pc, 4, None)
        raise RuntimeError('QEMU callback budget exceeded')
