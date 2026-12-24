from lib import lists_store


def test_lists_crud(tmp_path):
    profile = tmp_path / "profiles" / "person2"
    (profile / "workspace").mkdir(parents=True)
    row = lists_store.add_list(profile, "Groceries")
    assert row["id"].startswith("l-")
    result = lists_store.add_item(profile, row["id"], "Milk")
    item_id = result["item"]["id"]
    checked = lists_store.set_checked(profile, row["id"], item_id, True)
    assert checked["item"]["checked"] is True
    lists_store.delete_item(profile, row["id"], item_id)
    final = lists_store.get_list(profile, row["id"])
    assert final["items"] == []
    lists_store.delete_list(profile, row["id"])
    assert lists_store.get_list(profile, row["id"]) is None
