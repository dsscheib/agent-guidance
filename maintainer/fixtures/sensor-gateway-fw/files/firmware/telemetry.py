from firmware.adc import ALARM_HIGH_C, read_channel_celsius
from protocol.frame import encode_telemetry_frame


def poll_and_enqueue(bus, ring, channel):
    temp_c = read_channel_celsius(bus, channel)
    alarm = temp_c > ALARM_HIGH_C
    pkt = {'channel': channel, 'temp_c': temp_c, 'high_temp_alarm': alarm,
           'frame': encode_telemetry_frame(channel, temp_c, alarm)}
    ring.isr_push(pkt)
    return pkt
