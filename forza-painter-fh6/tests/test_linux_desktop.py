from types import SimpleNamespace
import pytest
from linux_desktop import wheel_units
from text.ui.help_hint import _scroll_amount_from_wheel_event

@pytest.mark.parametrize('num,delta,wanted',[(4,0,-1),(5,0,1),(None,120,-1),(None,-120,1),(None,1,-1),(None,-1,1),(None,240,-2),(None,0,0)])
def test_linux_and_small_delta_wheels(num,delta,wanted):
    event=SimpleNamespace(num=num,delta=delta)
    assert wheel_units(event)==wanted
    assert _scroll_amount_from_wheel_event(event)==wanted
