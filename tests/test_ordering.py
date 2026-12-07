import random

import pytest

from todo.domain.ordering import DIGITS, FIRST_KEY, OrderError, key_between


def test_first_key():
    assert key_between(None, None) == FIRST_KEY


def test_append_sorts_after_and_prepend_sorts_before():
    a = key_between(None, None)
    b = key_between(a, None)
    c = key_between(b, None)
    z = key_between(None, a)
    assert z < a < b < c


def test_between_two_keys():
    a, c = "i", "k"
    b = key_between(a, c)
    assert a < b < c


def test_between_adjacent_keys_goes_deeper():
    b = key_between("i", "j")
    assert "i" < b < "j"


def test_validation():
    with pytest.raises(OrderError):
        key_between("b", "a")
    with pytest.raises(OrderError):
        key_between("a", "a")
    with pytest.raises(OrderError):
        key_between("a0", None)  # ends in the lowest digit
    with pytest.raises(OrderError):
        key_between("A", None)  # not in the alphabet
    with pytest.raises(OrderError):
        key_between("", None)


def test_repeated_prepend_never_runs_out():
    key = FIRST_KEY
    seen = [key]
    for _ in range(300):
        key = key_between(None, key)
        assert key < seen[-1]
        assert key[-1] != "0"
        seen.append(key)


def test_repeated_append_stays_short():
    key = FIRST_KEY
    for _ in range(300):
        key = key_between(key, None)
    assert len(key) < 20


def test_repeated_insert_at_same_spot():
    low, high = "i", "j"
    for _ in range(200):
        mid = key_between(low, high)
        assert low < mid < high
        high = mid


def test_random_insertions_stay_sorted_and_unique():
    rng = random.Random(1234)
    keys: list[str] = []
    for _ in range(2000):
        i = rng.randint(0, len(keys))
        before = keys[i - 1] if i > 0 else None
        after = keys[i] if i < len(keys) else None
        new = key_between(before, after)
        assert all(c in DIGITS for c in new)
        assert new[-1] != "0"
        keys.insert(i, new)
    assert keys == sorted(keys)
    assert len(set(keys)) == len(keys)
