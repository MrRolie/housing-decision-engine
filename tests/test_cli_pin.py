"""The CLI's bytes, pinned: stdout, stderr and the exit code of every case in
`tests/cli_pin.py`, compared to the committed capture in
`tests/fixtures/cli_pin/`. A change that means to move an output regenerates
the capture (`uv run python -m tests.cli_pin --write`) and the diff says what
moved; a change that does not mean to fails here."""

import pytest

from tests.cli_pin import CAPTURE, cases, manifest, run_cli

_CASES = cases()


def test_the_capture_holds_every_case_and_no_other():
    assert sorted(manifest()) == sorted(name for name, _ in _CASES)


@pytest.mark.parametrize("name,argv", _CASES, ids=[name for name, _ in _CASES])
def test_cli_output_is_byte_identical_to_the_capture(name, argv):
    pinned = manifest()[name]
    assert pinned["argv"] == argv
    code, out, err = run_cli(argv)
    assert code == pinned["exit"]
    assert out.encode("utf-8") == (CAPTURE / f"{name}.stdout").read_bytes()
    assert err.encode("utf-8") == (CAPTURE / f"{name}.stderr").read_bytes()
