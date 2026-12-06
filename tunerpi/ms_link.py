"""Serial link to an MS2/Extra MicroSquirt (newserial msEnvelope_1.0 + legacy)."""
import os
import select
import struct
import termios
import time
import tty
import zlib

BAUD = {9600: termios.B9600, 19200: termios.B19200, 38400: termios.B38400, 57600: termios.B57600,
        115200: termios.B115200}


class LinkError(IOError):
    pass


class SerialPort:
    def __init__(self, path, baud=115200):
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        self._buf = bytearray()
        try:
            tty.setraw(self.fd)
            attrs = termios.tcgetattr(self.fd)
            attrs[4] = attrs[5] = BAUD.get(baud, termios.B115200)
            attrs[2] |= termios.CLOCAL | termios.CREAD
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        except termios.error:
            pass                                   # pty in tests
        self.flush()

    def flush(self):
        self._buf.clear()
        try:
            termios.tcflush(self.fd, termios.TCIOFLUSH)
        except termios.error:
            while self._read_some(0):
                pass

    def write(self, data):
        view = memoryview(data)
        while view:
            n = os.write(self.fd, view)
            view = view[n:]

    def _read_some(self, timeout):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return b''
        try:
            return os.read(self.fd, 4096)
        except BlockingIOError:
            return b''

    def read_available(self, timeout):
        if self._buf:
            out = bytes(self._buf); self._buf.clear()
            return out
        return self._read_some(timeout)

    def read_exact(self, n, timeout):
        deadline = time.monotonic() + timeout
        while len(self._buf) < n:
            left = deadline - time.monotonic()
            if left <= 0:
                got = len(self._buf)
                self._buf.clear()
                raise LinkError(f'timeout: wanted {n} bytes, got {got}')
            self._buf += self._read_some(left)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


def envelope(payload):
    return struct.pack('>H', len(payload)) + payload + struct.pack('>I', zlib.crc32(payload) & 0xFFFFFFFF)


class MSLink:
    """Owns the ECU serial port: verifies the signature, then polls output channels."""

    def __init__(self, definition, path='/dev/microsquirt', baud=115200, timeout=0.5):
        self.d, self.path, self.baud, self.timeout = definition, path, baud, timeout
        self.port = None
        self.mode = None            # 'envelope' or 'legacy'
        self.signature = ''

    def open(self):
        self.close()
        self.port = SerialPort(self.path, self.baud)
        time.sleep(0.2)
        modes = ('envelope', 'legacy') if self.d.envelope else ('legacy', 'envelope')
        last = None
        for mode in modes:
            try:
                self.mode = mode
                self.signature = self._command(b'Q').split(b'\0')[0].decode('latin-1').strip()
                if self.signature:
                    return self.signature
            except LinkError as exc:
                last = f'{last}; {mode}: {exc}' if last else f'{mode}: {exc}'
                self.port.flush()
        raise LinkError(f'ECU did not answer signature query ({last})')

    def _command(self, payload, expect=None):
        if self.mode == 'envelope':
            self.port.write(envelope(payload))
            size = struct.unpack('>H', self.port.read_exact(2, self.timeout))[0]
            if size == 0 or size > 4096:
                raise LinkError(f'bad length {size}')
            body = self.port.read_exact(size, self.timeout)
            crc = struct.unpack('>I', self.port.read_exact(4, self.timeout))[0]
            if zlib.crc32(body) & 0xFFFFFFFF != crc:
                raise LinkError('CRC mismatch')
            if body[0] >= 0x80:
                raise LinkError(f'ECU error flag 0x{body[0]:02x}')
            return body[1:]
        # legacy: raw command, raw answer
        self.port.write(payload)
        if expect is None:                       # signature: read until quiet
            data, deadline = bytearray(), time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                chunk = self.port.read_available(0.08)
                if chunk:
                    data += chunk
                elif data:
                    break
            if not data:
                raise LinkError('no answer')
            return bytes(data)
        return self.port.read_exact(expect, self.timeout)

    def read_block(self):
        size = self.d.och_block_size
        cmd = self.d.och_command
        if b'%2o' in cmd:                        # r<can><table>%2o%2c -> offset 0, count size
            cmd = cmd.replace(b'%2o', b'\x00\x00').replace(b'%2c', struct.pack('>H', size))
        data = self._command(cmd, expect=size)
        if len(data) < size:
            raise LinkError(f'short block {len(data)}/{size}')
        return data[:size]

    def close(self):
        if self.port:
            self.port.close()
        self.port = None
