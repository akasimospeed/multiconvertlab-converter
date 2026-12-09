from converter.ratelimit import RateLimiter


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_allows_up_to_limit_then_refuses():
    clock = Clock()
    rl = RateLimiter(3, 3600, clock)
    assert [rl.allow('a') for _ in range(4)] == [True, True, True, False]


def test_refused_calls_do_not_count_and_keys_are_separate():
    clock = Clock()
    rl = RateLimiter(1, 3600, clock)
    assert rl.allow('a')
    for _ in range(5):
        assert not rl.allow('a')
    assert rl.allow('b')
    clock.t += 3601
    assert rl.allow('a')


def test_window_slides():
    clock = Clock()
    rl = RateLimiter(2, 100, clock)
    assert rl.allow('a')
    clock.t += 60
    assert rl.allow('a')
    assert not rl.allow('a')
    clock.t += 41  # the first call is now 101 s old
    assert rl.allow('a')
    assert not rl.allow('a')


def test_check_does_not_record():
    clock = Clock()
    rl = RateLimiter(1, 100, clock)
    assert rl.check('a') and rl.check('a')
    rl.record('a')
    assert not rl.check('a')


def test_empty_keys_are_forgotten():
    clock = Clock()
    rl = RateLimiter(1, 10, clock)
    rl.allow('a')
    clock.t += 11
    rl.prune()
    assert rl.tracked() == 0
