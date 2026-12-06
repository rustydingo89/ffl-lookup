"""ffl-lookup: search the public ATF FFL list by ZIP, radius or license number.

Library entry point: :class:`ffl_lookup.FFLLookup`. The ``ffl-lookup`` command and
the web tool are thin wrappers around it.
"""

from .api import (
    DataStatus,
    Dealer,
    FetchError,
    FFLLookup,
    LicenseError,
    LookupInputError,
    SearchResult,
    StoreError,
    UpdateReport,
)

__version__ = "0.2.0"

__all__ = [
    "DataStatus",
    "Dealer",
    "FFLLookup",
    "FetchError",
    "LicenseError",
    "LookupInputError",
    "SearchResult",
    "StoreError",
    "UpdateReport",
    "__version__",
]
