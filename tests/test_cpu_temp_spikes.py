from backend.app.services import watchdog


def test_brief_cpu_spike_is_ignored_but_sustained_heat_counts(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(watchdog.time, "time", lambda: clock[0])
    watchdog._CPU_TEMP_HISTORY.clear()
    for t, temp in ((0, 38.0), (15, 100.0), (30, 39.0)):  # one turbo spike
        clock[0] = 1000.0 + t
        watchdog._CPU_TEMP_HISTORY.append((clock[0], temp))
    assert watchdog.cpu_temp_sustained() == 38.0
    watchdog._CPU_TEMP_HISTORY.clear()
    for t in (0, 15, 30):  # hot the whole time
        clock[0] = 1000.0 + t
        watchdog._CPU_TEMP_HISTORY.append((clock[0], 99.0))
    assert watchdog.cpu_temp_sustained() == 99.0
    watchdog._CPU_TEMP_HISTORY.clear()
