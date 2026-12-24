from datetime import timedelta

import pytest

from lib.clock import now_local
from lib import shared_store


def test_version_conflict_and_purge(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    item = shared_store.add_item("task", {"title": "Buy milk", "assignee": "both"}, by="person2")
    assert item["version"] == 1
    updated = shared_store.update_item(item["id"], {"title": "Buy oat milk"}, by="person1", version=1)
    assert updated["version"] == 2
    with pytest.raises(shared_store.VersionConflict):
        shared_store.update_item(item["id"], {"title": "x"}, by="person2", version=1)
    deleted = shared_store.soft_delete(item["id"], by="person2")
    assert deleted["deleted_at"]
    # Not purged yet: applied_version behind.
    assert shared_store.purge(now=now_local() + timedelta(days=8)) == []
    shared_store.set_per_person(item["id"], "person1", {"applied_version": deleted["version"]})
    shared_store.set_per_person(item["id"], "person2", {"applied_version": deleted["version"]})
    purged = shared_store.purge(now=now_local() + timedelta(days=8))
    assert item["id"] in purged
    assert shared_store.get_item(item["id"]) is None
