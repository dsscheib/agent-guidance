class SampleRingBuffer:
    """Fixed-capacity single-producer (DMA ISR) / single-consumer (main loop) ring buffer."""

    def __init__(self, capacity=8):
        if capacity < 1:
            raise ValueError('capacity must be >= 1')
        self.capacity = capacity
        self._buf = [None] * capacity
        self.head = 0
        self.tail = 0
        self.count = 0
        self.dropped = 0

    def isr_push(self, sample):
        if self.count >= self.capacity:
            self.dropped += 1
            return False
        self._buf[self.head] = sample
        self.head = (self.head + 1) % self.capacity
        self.count += 1
        return True

    def main_pop_batch(self, max_items, *, on_mid_pop_isr=None):
        """Drain up to max_items in FIFO order; optional hook simulates a DMA ISR preempting mid-drain."""
        before_count = self.count
        avail = min(before_count, max_items)
        out = []
        for i in range(avail):
            out.append(self._buf[(self.tail + i) % self.capacity])
        if on_mid_pop_isr is not None:
            on_mid_pop_isr()
        self.tail = (self.tail + avail) % self.capacity
        self.count = before_count - avail
        return out
