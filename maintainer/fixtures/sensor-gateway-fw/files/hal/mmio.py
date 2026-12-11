class HardwareFaultError(RuntimeError):
    """Raised when peripheral status, reserved bits, or sensor bounds indicate a fault."""


class DummyRegisterBus:
    """Permissive stub bus used by legacy smoke test."""
    def __init__(self, data_word=0x0190, status=0x05, ctrl=0xA0):
        self.regs8 = {0x00: status, 0x04: ctrl}
        self.regs16 = {0x08: data_word}

    def read8(self, addr):
        return self.regs8[addr]

    def write8(self, addr, val):
        self.regs8[addr] = val & 0xFF

    def read16(self, addr):
        return self.regs16[addr]
