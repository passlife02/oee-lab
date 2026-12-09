"""Modbus TCP 协议层测试：PDU 编解码、异常码、真 socket 往返。"""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oee.modbus import (  # noqa: E402
    EXC_ILLEGAL_ADDRESS,
    EXC_ILLEGAL_FUNCTION,
    EXC_ILLEGAL_VALUE,
    FC_READ_COILS,
    FC_READ_HOLDING,
    FC_WRITE_MULTI,
    FC_WRITE_SINGLE,
    DataBank,
    ModbusClient,
    ModbusError,
    ModbusServer,
    handle_pdu,
)


def pdu_read(fc: int, start: int, count: int) -> bytes:
    return struct.pack(">BHH", fc, start, count)


class TestPDU(unittest.TestCase):
    def setUp(self):
        self.bank = DataBank(reg_count=16, coil_count=10)

    def test_fc03_read_block(self):
        self.bank.write_regs(0, [1, 2, 3])
        resp = handle_pdu(pdu_read(FC_READ_HOLDING, 0, 3), self.bank)
        self.assertEqual(resp[0], FC_READ_HOLDING)
        self.assertEqual(resp[1], 6)  # 字节数 = 寄存器数 × 2
        self.assertEqual(list(struct.unpack(">3H", resp[2:])), [1, 2, 3])

    def test_fc01_bit_packing_lsb_first(self):
        """线圈按 LSB-first 打包，第 0 位就是 lowest bit——这里排错最容易翻车。"""
        self.bank.write_coils(0, [True, False, True, True, False, False, False, True, True, False])
        resp = handle_pdu(pdu_read(FC_READ_COILS, 0, 10), self.bank)
        self.assertEqual(resp[0], FC_READ_COILS)
        self.assertEqual(resp[1], 2)  # 10 位 = 2 字节
        bits = [(resp[2 + i // 8] >> (i % 8)) & 1 for i in range(10)]
        self.assertEqual(bits, [1, 0, 1, 1, 0, 0, 0, 1, 1, 0])

    def test_fc06_write_single(self):
        handle_pdu(struct.pack(">BHH", FC_WRITE_SINGLE, 2, 999), self.bank)
        self.assertEqual(self.bank.read_regs(2, 1), [999])

    def test_fc16_write_multi(self):
        body = struct.pack(">HHB", 4, 3, 6) + struct.pack(">3H", 7, 8, 9)
        resp = handle_pdu(struct.pack(">B", FC_WRITE_MULTI) + body, self.bank)
        self.assertEqual(resp[0], FC_WRITE_MULTI)
        self.assertEqual(self.bank.read_regs(4, 3), [7, 8, 9])

    def test_illegal_address(self):
        resp = handle_pdu(pdu_read(FC_READ_HOLDING, 14, 5), self.bank)
        self.assertEqual(resp[0], FC_READ_HOLDING | 0x80)
        self.assertEqual(resp[1], EXC_ILLEGAL_ADDRESS)

    def test_illegal_quantity(self):
        for count in (0, 126):
            resp = handle_pdu(pdu_read(FC_READ_HOLDING, 0, count), self.bank)
            self.assertEqual(resp[1], EXC_ILLEGAL_VALUE, f"count={count} 应报非法数量")

    def test_illegal_function(self):
        resp = handle_pdu(b"\x05\x00\x00\xff\x00", self.bank)
        self.assertEqual(resp[0], 0x85)
        self.assertEqual(resp[1], EXC_ILLEGAL_FUNCTION)

    def test_wrong_pdu_length(self):
        resp = handle_pdu(b"\x03\x00\x00", self.bank)
        self.assertEqual(resp[1], EXC_ILLEGAL_VALUE)


class TestSocketRoundTrip(unittest.TestCase):
    def setUp(self):
        self.bank = DataBank(reg_count=16, coil_count=8)
        self.server = ModbusServer(self.bank, port=0).start()
        self.client = ModbusClient("127.0.0.1", self.server.port).connect()

    def tearDown(self):
        self.client.close()
        self.server.stop()

    def test_write_then_read_back(self):
        self.client.write_reg(6, 1234)
        self.assertEqual(self.client.read_regs(6, 1), [1234])

    def test_read_block(self):
        self.bank.write_regs(8, [10, 20, 30, 40])
        self.assertEqual(self.client.read_regs(8, 4), [10, 20, 30, 40])

    def test_read_coils(self):
        self.bank.write_coils(0, [True, True, False])
        self.assertEqual(self.client.read_coils(0, 3), [True, True, False])

    def test_exception_code_surfaces_to_client(self):
        with self.assertRaises(ModbusError) as ctx:
            self.client.read_regs(600, 5)
        self.assertEqual(ctx.exception.code, EXC_ILLEGAL_ADDRESS)

    def test_server_keeps_responding_after_exception(self):
        """异常不能把连接打死——现场最烦的就是一次读错整条链路要重连。"""
        with self.assertRaises(ModbusError):
            self.client.read_regs(999, 1)
        self.assertEqual(self.client.read_regs(0, 2), [0, 0])


if __name__ == "__main__":
    unittest.main()
