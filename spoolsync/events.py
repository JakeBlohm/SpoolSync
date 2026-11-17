from __future__ import annotations


class EventBus:
    def __init__(self):
        self._subscribers = []
        self.history = []

    def subscribe(self, fn):
        self._subscribers.append(fn)

    def publish(self, name: str, data: dict):
        self.history.append((name, data))
        if len(self.history) > 50:
            self.history = self.history[-50:]

        for fn in list(self._subscribers):
            try:
                fn(name, data)
            except Exception as exc:
                print(f"EventBus subscriber error for {name!r}: {exc}")
