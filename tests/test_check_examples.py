"""The examples check allows functional production lines only as written, in their own file."""

import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location(
    "check_examples", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "check_examples.py")
check_examples = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_examples)


def test_allowed_production_line_is_exact_and_file_bound():
    [(path, line)] = check_examples.ALLOWED_LINES
    assert check_examples.problems_in(path, line) == []
    assert check_examples.problems_in("tests/test_other.py", line)
    assert check_examples.problems_in(path, line.replace("172.16.0.0/12", "172.16.0.0/16"))  # example-ok: an edited copy of the allowed line must be flagged
    assert check_examples.problems_in(path, line + "\n" + line.replace("10.0.0.0/8", "10.1.0.0/16"))  # example-ok: a second, edited line must still be flagged
