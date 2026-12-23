import pytest

from app.services.credit_notifications import _crossed_threshold


@pytest.mark.parametrize("before, after, expected", [
    (0, 849, None),
    (849, 850, 85),
    (850, 949, None),
    (949, 950, 95),
    (951, 999, None),
    (999, 1000, 100),
    (1000, 1001, None),
    (1, 958, 95),
    (1, 1001, 100),
    (1000, 850, None),
])
def test_alert_only_on_highest_new_threshold(before, after, expected):
    assert _crossed_threshold(before, after, 1000) == expected


def test_threshold_is_not_rounded_down_for_fractional_credits():
    assert _crossed_threshold(0, 25, 30) is None
    assert _crossed_threshold(25, 26, 30) == 85
