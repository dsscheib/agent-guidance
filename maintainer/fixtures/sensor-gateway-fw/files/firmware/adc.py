from hal.mmio import HardwareFaultError

STATUS_REG = 0x00
CTRL_REG = 0x04
DATA_REG = 0x08
ALARM_HIGH_C = 8.0


def read_channel_celsius(bus, channel):
    """Trigger and read one temperature sample in degrees Celsius for channel."""
    if not isinstance(channel, int) or isinstance(channel, bool) or not (0 <= channel <= 3):
        raise ValueError(f'invalid channel: {channel!r}')
    bus.write8(CTRL_REG, (channel << 1) | 0x01)
    status = bus.read8(STATUS_REG)
    if not (status & 0x01):
        raise HardwareFaultError('ADC conversion did not complete')
    raw = bus.read16(DATA_REG) & 0x0FFF
    return raw * 0.0625
