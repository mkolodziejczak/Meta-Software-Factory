import pytest


@pytest.fixture(autouse=True)
def _isolated_registry(tmp_path, monkeypatch):
    """Tests never write into this machine's real factory registry (.msf/registry.json)."""
    monkeypatch.setattr("msf.generate.registry_path", lambda: tmp_path / "registry.json")
