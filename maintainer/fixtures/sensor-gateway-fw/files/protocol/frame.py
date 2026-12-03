import struct
from protocol.crc8 import crc8_ccitt


def encode_telemetry_frame(channel: int, temp_c: float, alarm: bool) -> bytes:
    deci_c = int(round(temp_c * 16))
    payload = struct.pack('>BhB', channel, deci_c, 1 if alarm else 0)
    return payload + bytes([crc8_ccitt(payload)])
