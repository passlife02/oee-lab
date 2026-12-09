"""最小 Modbus TCP 服务端 / 客户端：只做产线 OEE 用得到的部分。

支持的功能码：
    FC01 读线圈、FC02 读离散输入、FC03 读保持寄存器、FC04 读输入寄存器、
    FC06 写单个寄存器、FC16 写多个寄存器。

异常码按规范返回：0x01 功能码不支持、0x02 地址越界、0x03 数量越界。
不带 RTU 的 CRC（TCP 有帧长，不需要），也不做串口。
"""

from __future__ import annotations

import socket
import socketserver
import struct
import threading

MBAP_LEN = 7

FC_READ_COILS = 0x01
FC_READ_DISCRETE = 0x02
FC_READ_HOLDING = 0x03
FC_READ_INPUT = 0x04
FC_WRITE_SINGLE = 0x06
FC_WRITE_MULTI = 0x10

EXC_ILLEGAL_FUNCTION = 0x01
EXC_ILLEGAL_ADDRESS = 0x02
EXC_ILLEGAL_VALUE = 0x03


class ModbusError(Exception):
    """服务端返回的异常响应。"""

    def __init__(self, code: int, message: str = "") -> None:
        self.code = code
        self.message = message or f"Modbus 异常码 0x{code:02X}"
        super().__init__(self.message)


class DataBank:
    """服务端的数据区。寄存器是 16 位无符号，线圈是 bool。"""

    def __init__(self, reg_count: int = 64, coil_count: int = 64) -> None:
        self.regs = [0] * reg_count
        self.coils = [False] * coil_count
        self.lock = threading.Lock()

    # 供外部（仿真器）写入
    def write_regs(self, start: int, values: list[int]) -> None:
        with self.lock:
            for i, v in enumerate(values):
                self.regs[start + i] = v & 0xFFFF

    def write_coils(self, start: int, values: list[bool]) -> None:
        with self.lock:
            for i, v in enumerate(values):
                self.coils[start + i] = bool(v)

    # 供协议层读取
    def read_regs(self, start: int, count: int) -> list[int]:
        with self.lock:
            return list(self.regs[start:start + count])

    def read_coils(self, start: int, count: int) -> list[bool]:
        with self.lock:
            return list(self.coils[start:start + count])


def _exc(fc: int, code: int) -> bytes:
    return struct.pack(">BB", fc | 0x80, code)


def handle_pdu(pdu: bytes, bank: DataBank) -> bytes:
    """处理一个 PDU（不含 MBAP），返回响应 PDU。纯函数，方便单测。"""
    if len(pdu) < 1:
        raise ValueError("空 PDU")
    fc = pdu[0]

    if fc in (FC_READ_COILS, FC_READ_DISCRETE, FC_READ_HOLDING, FC_READ_INPUT):
        if len(pdu) != 5:
            return _exc(fc, EXC_ILLEGAL_VALUE)
        start, count = struct.unpack(">HH", pdu[1:5])
        if not 1 <= count <= 125:
            return _exc(fc, EXC_ILLEGAL_VALUE)
        if fc in (FC_READ_HOLDING, FC_READ_INPUT):
            if start + count > len(bank.regs):
                return _exc(fc, EXC_ILLEGAL_ADDRESS)
            vals = bank.read_regs(start, count)
            payload = struct.pack(">B", count * 2) + struct.pack(f">{count}H", *vals)
        else:
            if start + count > len(bank.coils):
                return _exc(fc, EXC_ILLEGAL_ADDRESS)
            bits = bank.read_coils(start, count)
            nbytes = (count + 7) // 8
            buf = bytearray(nbytes)
            for i, b in enumerate(bits):
                if b:
                    buf[i // 8] |= 1 << (i % 8)
            payload = struct.pack(">B", nbytes) + bytes(buf)
        return struct.pack(">B", fc) + payload

    if fc == FC_WRITE_SINGLE:
        if len(pdu) != 5:
            return _exc(fc, EXC_ILLEGAL_VALUE)
        addr, value = struct.unpack(">HH", pdu[1:5])
        if addr >= len(bank.regs):
            return _exc(fc, EXC_ILLEGAL_ADDRESS)
        bank.write_regs(addr, [value])
        return pdu

    if fc == FC_WRITE_MULTI:
        if len(pdu) < 6:
            return _exc(fc, EXC_ILLEGAL_VALUE)
        start, count, nbytes = struct.unpack(">HHB", pdu[1:6])
        if count == 0 or count > 123 or len(pdu) != 6 + nbytes or nbytes != count * 2:
            return _exc(fc, EXC_ILLEGAL_VALUE)
        if start + count > len(bank.regs):
            return _exc(fc, EXC_ILLEGAL_ADDRESS)
        values = list(struct.unpack(f">{count}H", pdu[6:6 + nbytes]))
        bank.write_regs(start, values)
        return struct.pack(">BHH", fc, start, count)

    return _exc(fc, EXC_ILLEGAL_FUNCTION)


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:  # noqa: D102
        bank: DataBank = self.server.bank  # type: ignore[attr-defined]
        sock = self.request
        sock.settimeout(5.0)
        try:
            while True:
                head = self._recv_exact(sock, MBAP_LEN)
                if head is None:
                    return
                tid, pid, length, unit = struct.unpack(">HHHB", head)
                if pid != 0 or length < 2:
                    return
                body = self._recv_exact(sock, length - 1)
                if body is None:
                    return
                resp = handle_pdu(body, bank)
                out = struct.pack(">HHHB", tid, 0, len(resp) + 1, unit) + resp
                sock.sendall(out)
        except (ConnectionError, OSError):
            return

    @staticmethod
    def _recv_exact(sock: socket.socket, n: int) -> bytes | None:
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                return None
            buf += chunk
        return buf


class ModbusServer:
    """起一个线程化的 Modbus TCP 服务端，端口传 0 则由系统分配。"""

    def __init__(self, bank: DataBank, host: str = "127.0.0.1", port: int = 0) -> None:
        self.bank = bank
        self._srv = socketserver.ThreadingTCPServer((host, port), _Handler)
        self._srv.daemon_threads = True
        self._srv.bank = bank  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._srv.server_address[1]

    def start(self) -> "ModbusServer":
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()
        if self._thread:
            self._thread.join(timeout=2)


class ModbusClient:
    """同步客户端，够用就好：读线圈 / 读保持寄存器 / 写寄存器。"""

    def __init__(self, host: str = "127.0.0.1", port: int = 502, timeout: float = 3.0) -> None:
        self.host, self.port, self.timeout = host, port, timeout
        self._tid = 0
        self._sock: socket.socket | None = None

    def connect(self) -> "ModbusClient":
        self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        return self

    def close(self) -> None:
        if self._sock:
            self._sock.close()
            self._sock = None

    def __enter__(self) -> "ModbusClient":
        return self.connect()

    def __exit__(self, *exc) -> None:
        self.close()

    def _call(self, pdu: bytes) -> bytes:
        if not self._sock:
            raise RuntimeError("未连接，先调用 connect()")
        self._tid = (self._tid + 1) & 0xFFFF
        frame = struct.pack(">HHHB", self._tid, 0, len(pdu) + 1, 1) + pdu
        self._sock.sendall(frame)
        head = self._recv(MBAP_LEN)
        tid, _pid, length, _unit = struct.unpack(">HHHB", head)
        body = self._recv(length - 1)
        if body[0] & 0x80:
            raise ModbusError(body[1])
        return body

    def _recv(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))  # type: ignore[union-attr]
            if not chunk:
                raise ConnectionError("连接被关闭")
            buf += chunk
        return buf

    def read_regs(self, start: int, count: int) -> list[int]:
        body = self._call(struct.pack(">BHH", FC_READ_HOLDING, start, count))
        return list(struct.unpack(f">{count}H", body[2:2 + count * 2]))

    def read_coils(self, start: int, count: int) -> list[bool]:
        body = self._call(struct.pack(">BHH", FC_READ_COILS, start, count))
        nbytes = body[1]
        data = body[2:2 + nbytes]
        return [bool(data[i // 8] >> (i % 8) & 1) for i in range(count)]

    def write_reg(self, addr: int, value: int) -> None:
        self._call(struct.pack(">BHH", FC_WRITE_SINGLE, addr, value & 0xFFFF))
