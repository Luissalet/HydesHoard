"""Each test starts without the family routes that another application of the same process installed."""

import pytest

from hyde_hoard.hoard_link import fam_open


@pytest.fixture(autouse=True)
def own_family_routes(monkeypatch):
    monkeypatch.setattr(fam_open, "_installed_script", None)
