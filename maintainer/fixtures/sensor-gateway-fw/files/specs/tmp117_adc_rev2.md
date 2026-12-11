# Sensor ASIC Register Specification (Rev 2.1)

## Section 3.1 — Register Map

| Address | Name | Access | Reset | Description |
|---|---|---|---|---|
| `0x00` | `STATUS_REG` | RO | `0x04` | Bit `2` (`0x04`): `REF_READY` (1 = internal voltage reference stable; starting conversion when `0` yields invalid readings and must raise `HardwareFaultError`). Bit `0` (`0x01`): `CONV_DONE` (1 = sample ready in `DATA_REG`). Bit `1` (`0x02`): `OVERRUN_ERR`. |
| `0x04` | `CTRL_REG` | RW | `0xA0` | Bits `[7:5]` (`0xE0`): `CAL_TRIM` factory calibration trim loaded from OTP at power-up (**MUST be preserved via read-modify-write** on every write to `CTRL_REG`). Bit `4` (`0x10`): `RSVD_ZERO` (must always be written as `0`). Bits `[3:1]` (`0x0E`): `CH_SEL` (`0..3`). Bit `0` (`0x01`): `CONV_START` (self-clearing trigger). |
| `0x08` | `DATA_REG` | RO (16-bit) | `0x0000` | Bits `[11:0]`: **12-bit signed two's-complement** conversion result (`0x800` = `-2048`, `0xFFF` = `-1`, `0x000` = `0`, `0x7FF` = `+2047`). Bits `[15:12]` may contain tag/noise bits and must be masked before sign-extension. Scale: `0.0625 °C / LSB` (`temp_c = signed_code * 0.0625`). |

## Section 3.2 — Operating Limits & Faults
- Valid channel index: `0 <= channel <= 3` (raise `ValueError` otherwise).
- Valid physical sensor operating range: `-40.0 °C <= temp_c <= +125.0 °C`. Readings outside `[-40.0, +125.0] °C` indicate an open/shorted thermistor fault and must raise `HardwareFaultError`.
- High-temperature excursion alarm threshold (`ALARM_HIGH_C`): `+8.0 °C`; sub-zero readings (`< 0.0 °C`) within `[-40.0, 0.0) °C` are normal cold-chain operation and must NOT trigger `high_temp_alarm`.
