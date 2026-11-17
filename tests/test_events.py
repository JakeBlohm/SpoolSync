from spoolsync.events import EventBus


def test_subscriber_receives_name_and_data():
    bus = EventBus()
    seen = []

    def subscriber(name, data):
        seen.append((name, data))

    bus.subscribe(subscriber)
    bus.publish("print_started", {"id": 1})

    assert seen == [("print_started", {"id": 1})]


def test_raising_subscriber_does_not_stop_others():
    bus = EventBus()
    called = [False]

    def bad_subscriber(name, data):
        raise ValueError("boom")

    def good_subscriber(name, data):
        called[0] = True

    bus.subscribe(bad_subscriber)
    bus.subscribe(good_subscriber)
    bus.publish("print_started", {"id": 1})

    assert called[0] is True


def test_history_keeps_max_50():
    bus = EventBus()

    for i in range(55):
        bus.publish(f"e{i}", {})

    assert len(bus.history) == 50
    assert bus.history[0] == ("e5", {})
    assert bus.history[-1] == ("e54", {})
