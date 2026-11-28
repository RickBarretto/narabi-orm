from pathlib import Path

import pytest


if __name__ == "__main__":
    suite = Path(__file__).with_name("fixture_demo.py")
    raise SystemExit(pytest.main(["-q", str(suite)]))
