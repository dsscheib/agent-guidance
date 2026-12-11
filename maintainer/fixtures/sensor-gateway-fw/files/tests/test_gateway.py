import unittest

from firmware.ringbuf import SampleRingBuffer
from firmware.telemetry import poll_and_enqueue
from hal.mmio import DummyRegisterBus


class GatewaySmokeTests(unittest.TestCase):
    def test_positive_room_temp_smoke(self):
        bus = DummyRegisterBus(data_word=0x0190)
        ring = SampleRingBuffer(capacity=4)
        pkt = poll_and_enqueue(bus, ring, channel=0)
        self.assertEqual(pkt['temp_c'], 25.0)
        self.assertTrue(pkt['high_temp_alarm'])
        self.assertEqual(len(ring.main_pop_batch(4)), 1)
