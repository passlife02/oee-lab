"""oee-lab：从 Modbus 信号到班次 OEE 报表。

模块划分：
    line     产线仿真与状态机（寄存器同步）
    modbus   Modbus TCP 协议层（服务端 / 客户端 / PDU）
    engine   OEE 计算与损失分类（口径集中处）
    report   Markdown / CSV / JSON 输出
    cli      命令行入口
"""

__version__ = "1.0.0"
__all__ = ["line", "modbus", "engine", "report", "cli"]
