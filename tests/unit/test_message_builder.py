from lib.mail import build_draft


def test_new_draft_has_no_thread_headers():
    msg = build_draft(
        from_addr="me@example.com",
        to_addr="ada@example.com",
        subject="Site visit",
        body="Can we meet Tuesday?",
        message_id="<new@local>",
    )
    assert msg["Subject"] == "Site visit"
    assert msg["In-Reply-To"] is None
    assert msg["References"] is None
    assert "Can we meet Tuesday?" in msg.get_content()
    assert msg.as_bytes().split(b"\n")[0].lower().startswith(b"from:")


def test_reply_sets_threading_and_re_subject():
    msg = build_draft(
        from_addr="me@example.com",
        to_addr="ada@example.com",
        subject="Site visit",
        body="Tuesday works.",
        in_reply_to="<orig@mail.example.com>",
        references="<orig@mail.example.com>",
        message_id="<reply@local>",
    )
    assert msg["Subject"] == "Re: Site visit"
    assert msg["In-Reply-To"] == "<orig@mail.example.com>"
    assert msg["References"] == "<orig@mail.example.com>"


def test_reply_keeps_existing_re_prefix():
    msg = build_draft(
        from_addr="me@example.com",
        to_addr="ada@example.com",
        subject="Re: Site visit",
        body="ok",
        in_reply_to="<orig@mail.example.com>",
    )
    assert msg["Subject"] == "Re: Site visit"
