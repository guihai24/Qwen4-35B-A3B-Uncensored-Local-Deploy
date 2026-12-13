class LRUCache:
    def __init__(self, capacity, ttl, clock):
        if capacity <= 0 or (ttl is not None and ttl < 0): raise ValueError('invalid')
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.data, self.order = {}, []
    def _remove(self, key):
        del self.data[key]
        self.order.remove(key)
    def get(self, key):
        if key not in self.data: return None
        value,expiry = self.data[key]
        if expiry is not None and self.clock() >= expiry:
            self._remove(key)
            return None
        self.order.remove(key)
        self.order.append(key)
        return value
    def put(self, key, value):
        now = self.clock()
        for other in list(self.data):
            expiry = self.data[other][1]
            if expiry is not None and now >= expiry: self._remove(other)
        if key in self.data: self._remove(key)
        self.data[key] = (value, None if self.ttl is None else now + self.ttl)
        self.order.append(key)
        while len(self.data) > self.capacity: self._remove(self.order[0])
