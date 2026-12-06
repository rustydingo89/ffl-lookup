# Roadmap

A short backlog for the people who use this: small dealers checking a transfer FFL, and the
tools that wrap it (like gun-shop-mcp's atf-ffl server). Work ships weekly (by Thursday) with
tests. Publishing to PyPI is the maintainer's call.

## Now (next week)

- **Publish to PyPI** once the maintainer approves the account and trusted publisher (see
  [docs/releasing.md](docs/releasing.md)). Then switch the README install line to
  `pip install ffl-lookup`. gun-shop-mcp's atf-ffl server needs this first.
- **Cut v0.2.1** for the packaging metadata, so the first PyPI upload is a tagged release.

## Next

- `ffl-lookup doctor`: one command that says which list month is loaded, whether ZIP
  centroids are present, and whether the list is getting old.
- A warning on search results when the loaded list is more than two months old.
- Windows check of the CLI and web tool (paths, the data folder, `python -m ffl_lookup`).

## Later

- Optional JSON output for every command (`--json`) so shell scripts can use it without the
  library.
- A Docker image for the web tool, for shops that want it on a back-office box.

## Done this week (Dec 6–10, 2026)

- Ready for PyPI, not published: full metadata, absolute README links and images, a
  switched-off trusted-publishing workflow, and a CI job that builds, runs
  `twine check --strict` and runs the wheel from a clean venv.
- Removed the unused `web-error.png` screenshot.
