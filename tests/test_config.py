from ffl_lookup.config import default_data_dir


def test_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("FFL_LOOKUP_HOME", str(tmp_path / "x"))
    assert default_data_dir() == tmp_path / "x"


def test_xdg_cache(monkeypatch, tmp_path):
    monkeypatch.delenv("FFL_LOOKUP_HOME", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert default_data_dir() == tmp_path / "ffl-lookup"


def test_home_fallback(monkeypatch):
    monkeypatch.delenv("FFL_LOOKUP_HOME", raising=False)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    assert default_data_dir().parts[-2:] == (".cache", "ffl-lookup")
