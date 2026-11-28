"""Inputs: Two tests each request the narabi_db fixture.

Output: The sample suite reports two passing tests. A table added by the first test is
absent in the second.

The fixture creates an isolated database file. Each test still needs to create or
migrate the schema it uses.
"""

from pathlib import Path

import pytest


if __name__ == "__main__":
    suite = Path(__file__).with_name("fixture_demo.py")
    raise SystemExit(pytest.main(["-q", str(suite)]))
