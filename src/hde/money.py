"""A dollar figure as every output prints it (rev-r11 S1): the sign before the
dollar sign, "-$368", where an f-string's `${x:,.0f}` printed "$-368"."""
from __future__ import annotations

from typing import Any, Optional


def percent(rate: float) -> str:
    """A rate as the answer's table prints it, `3.12%`: the one form for a
    figure a warning and the table both say (trial 15 A: the rent warning
    said 3.1% where the table said 3.12%)."""
    return f"{100 * rate:.2f}%"


def money(value: Any, places: Optional[int] = 0) -> str:
    """`$1,234` or `-$1,234` at `places` decimals (None: as `:,` prints the
    value); a figure that rounds to zero prints unsigned."""
    body = f"{abs(value):,}" if places is None else f"{abs(value):,.{places}f}"
    negative = value < 0 and body.strip("0.,") != ""
    return f"-${body}" if negative else f"${body}"
