from pathlib import Path

import pytest

from ffl_lookup import FFLLookup

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures():
    return FIX


@pytest.fixture
def ffl(tmp_path):
    """An FFLLookup with the synthetic mini list loaded into a temp cache."""
    lookup = FFLLookup(tmp_path / "cache")
    lookup.update(ffl_file=FIX / "mini-ffl-list.csv", zcta_file=FIX / "mini-zcta.txt", min_rows=1)
    return lookup
