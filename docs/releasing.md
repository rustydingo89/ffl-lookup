# Releasing to PyPI

**Status: not published.** The package builds and passes `twine check --strict`, CI installs
the built wheel in a clean environment on every push, and
[`release.yml`](../.github/workflows/release.yml) is ready but switched off. Nothing is
uploaded until the maintainer does the one-time setup below and turns it on.

PyPI name: `ffl-lookup` (command `ffl-lookup`, import `ffl_lookup`). No runtime dependencies.
[gun-shop-mcp](https://github.com/rustydingo89/gun-shop-mcp)'s atf-ffl server depends on it,
so publish this one first.

## One-time setup (maintainer only)

1. A PyPI account with 2FA, and one on test.pypi.org.
2. Add a **pending trusted publisher** for `ffl-lookup` on PyPI (Account, Publishing):
   owner `rustydingo89`, repository `ffl-lookup`, workflow `release.yml`, environment
   `pypi`. Same on test.pypi.org with environment `testpypi`. No API token is created.
3. In this repo's settings, create environments `pypi` and `testpypi`, each with a required
   reviewer.
4. Set the repository variable `PYPI_PUBLISH_ENABLED` to `true`.

## Each release

1. Bump `version` in `pyproject.toml` and `src/ffl_lookup/__init__.py`, update
   `CHANGELOG.md`, tag `vX.Y.Z`.
2. Actions, "Release to PyPI", Run workflow, target `testpypi`; check
   `uvx --index https://test.pypi.org/simple/ ffl-lookup --version`.
3. Run it again with target `pypi`.

## Check locally

```bash
uv build -o /tmp/dist
uvx twine check --strict /tmp/dist/*
```
