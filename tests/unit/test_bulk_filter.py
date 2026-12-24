from lib.mail import filter_envelopes, is_bulk


def test_noreply_is_bulk():
    assert is_bulk({"from": "noreply@lists.example.com"})
    assert is_bulk({"from": "No-Reply@example.com"})


def test_list_unsubscribe_is_bulk():
    assert is_bulk({"headers": {"List-Unsubscribe": "<mailto:x@example.com>"}})
    assert is_bulk({"from": "ada@example.com", "list_unsubscribe": "<http://x>"})


def test_human_sender_is_kept():
    assert not is_bulk({"from": "ada@example.com", "subject": "Hello"})


def test_filter_drops_bulk_and_old(now):
    rows = filter_envelopes(
        [
            {"from": "ada@example.com", "date": "2026-10-30T10:00:00+00:00", "subject": "Hi"},
            {"from": "noreply@x.com", "date": "2026-10-30T10:00:00+00:00", "subject": "Sale"},
            {"from": "ada@example.com", "date": "2026-10-01T10:00:00+00:00", "subject": "Old"},
        ],
        now=now,
    )
    assert len(rows) == 1
    assert rows[0]["subject"] == "Hi"
