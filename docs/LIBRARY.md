# Using ffl-lookup as a library

The search core is a plain importable package with no dependencies. The CLI and the web tool are
thin wrappers over it, so anything else (a script, a notebook, a chat tool or an MCP server) can
wrap it the same way.

```python
from ffl_lookup import FFLLookup, LookupInputError, StoreError, FetchError

ffl = FFLLookup()  # cache dir: $FFL_LOOKUP_HOME or ~/.cache/ffl-lookup
# or: FFLLookup("/var/lib/ffl-lookup")

ffl.status().ready  # False until the first update
ffl.update()  # download ATF list + ZIP centroids, build the cache
ffl.update(max_age_days=30)  # no-op (returns None) if the cache is fresh
ffl.update(ffl_file="1126-ffl-list.csv")  # use a list you downloaded yourself

result = ffl.search(zip="00144", radius=25, transfer_capable=True, limit=10)
result.to_dict()  # JSON-safe, same shape as `ffl-lookup search --json`
for dealer in result.dealers:
    print(dealer.license, dealer.business_name, dealer.distance_mi)
```

## `FFLLookup`

| Method | What it does |
| --- | --- |
| `status() -> DataStatus` | Describes the cache. Never raises; `ready` is `False` when there is none. |
| `update(...) -> UpdateReport \| None` | Fetches what you did not supply and rebuilds the cache atomically. Raises `FetchError` or `StoreError` and leaves the old cache untouched. |
| `search(...) -> SearchResult` | Read-only search. Raises `LookupInputError` for input a user can fix and `StoreError` if there is no cache. |

`search()` keyword arguments:

| Argument | Meaning |
| --- | --- |
| `zip` | 5-digit ZIP (9-digit accepted), or the first 3 digits for an area. |
| `radius` | Miles, 1 to 500. Needs a 5-digit `zip`. Sorted nearest first. |
| `license` | Full `R-DD-CCC-TT-EE-SSSSS`, leading parts (`1-57`), wildcards (`X`, `XX`, `*`), a 5-digit sequence number, or with `contains=True` any substring. |
| `name` | Part of the licensee or business name. |
| `state` | 2-letter code. |
| `types` | License type codes, e.g. `["01", "07"]`. |
| `transfer_capable` | Only types that can receive a shipped transfer (01, 02, 07, 08, 09, 10, 11). |
| `limit` | 1 to 500, default 25. `SearchResult.total` is the count before the limit. |

At least one of `zip`, `license`, `name`, `state` is required.

## Result shape

`SearchResult.to_dict()`:

```json
{
  "query": {"zip": "00144", "radius_mi": 25.0, "limit": 10},
  "count": 10, "total": 12, "truncated": true,
  "results": [{
    "license": "9-04-052-01-3C-00001", "license_type": "01",
    "license_type_name": "Dealer in firearms (other than destructive devices)",
    "name": "EXAMPLE TACTICAL LLC", "business_name": "Example Tactical 1 (DEMO)",
    "street": "677 Fictional Ave", "city": "Mockford", "state": "YY", "zip": "00144",
    "phone": "(555) 010-5027", "distance_mi": 0.0, "lat": 38.9, "lon": -100.0
  }],
  "data": {"ready": true, "list_code": "1126", "built_at": "...", "age_days": 3.2, "stale": false},
  "notes": ["Distances are ZIP-centroid estimates."],
  "disclaimer": "Source: ATF Federal Firearms Listings (public). ..."
}
```

The `disclaimer` and `notes` are there so a wrapper can pass them along to whoever reads the
answer. The ATF list does not say whether a dealer holds SOT status.

## Lower-level modules

`licenses.parse_query()`, `geo.haversine_mi()`, `fetch.fetch_atf()` and `store.build()` are importable
too, but `FFLLookup` is the supported surface.
