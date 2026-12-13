class TokenBucket:
    def __init__(self, capacity, rate, clock):
        if capacity <= 0 or rate < 0: raise ValueError('invalid')
        self.capacity, self.rate, self.clock = capacity, rate, clock
        self.tokens = capacity
        self.last = clock()
    def allow(self, amount=1):
        if amount < 0: raise ValueError('negative')
        now = max(self.last, self.clock())
        self.tokens = min(self.capacity, self.tokens + (now-self.last)*self.rate)
        self.last = now
        if self.tokens < amount: return False
        self.tokens -= amount
        return True
