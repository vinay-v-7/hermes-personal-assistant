import pytest

from lib import notes_store


def test_notes_crud(tmp_path):
    profile = tmp_path / "profiles" / "person1"
    (profile / "workspace").mkdir(parents=True)
    note = notes_store.add_note(profile, "Site visit", "Bring drawings.")
    assert note["id"].endswith("-site-visit") or "site-visit" in note["id"]
    assert notes_store.get_note(profile, note["id"])["body"].startswith("Bring")
    updated = notes_store.update_note(profile, note["id"], body="Updated body.")
    assert "Updated" in updated["body"]
    hits = notes_store.search_notes(profile, "Updated")
    assert len(hits) == 1
    removed = notes_store.delete_note(profile, note["id"])
    assert removed["id"] == note["id"]
    assert notes_store.get_note(profile, note["id"]) is None


def test_refuses_path_outside_notes(tmp_path):
    profile = tmp_path / "profiles" / "person1"
    (profile / "workspace" / "notes").mkdir(parents=True)
    with pytest.raises(ValueError, match="outside"):
        notes_store.get_note(profile, "../tasks")
    with pytest.raises(ValueError, match="outside"):
        notes_store.get_note(profile, r"..\..\other")
