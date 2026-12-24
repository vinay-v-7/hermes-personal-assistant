import pytest

from lib.mail import (
    MAILBOX_PERSONAL,
    MAILBOX_PROFESSIONAL,
    MailboxError,
    is_gmail_app_password,
    list_configured_mailboxes,
    mailbox_configured,
    normalize_mailbox,
    pick_draft_mailbox,
    require_app_password,
    resolve_requested_mailboxes,
)

PERSONAL_PW = "abcdefghijklmnop"
WORK_PW = "ponmlkjihgfedcba"

BOTH_ENV = {
    "GMAIL_ADDRESS": "me@example.com",
    "GMAIL_APP_PASSWORD": PERSONAL_PW,
    "GMAIL_PROFESSIONAL_ADDRESS": "work@example.com",
    "GMAIL_PROFESSIONAL_APP_PASSWORD": WORK_PW,
}


def test_normalize_mailbox_defaults_personal():
    assert normalize_mailbox(None) == MAILBOX_PERSONAL
    assert normalize_mailbox("professional") == MAILBOX_PROFESSIONAL


def test_normalize_mailbox_rejects_both_unless_allowed():
    with pytest.raises(MailboxError):
        normalize_mailbox("both")
    assert normalize_mailbox("both", allow_both=True) == "both"


def test_resolve_requested_mailboxes_expands_both():
    # "both" means the mailboxes that are actually set up, so zero, one or two.
    assert resolve_requested_mailboxes("both", BOTH_ENV) == [MAILBOX_PERSONAL, MAILBOX_PROFESSIONAL]
    assert resolve_requested_mailboxes("both", {k: v for k, v in BOTH_ENV.items() if "PROFESSIONAL" not in k}) == [
        MAILBOX_PERSONAL
    ]
    assert resolve_requested_mailboxes("both", {}) == []
    assert resolve_requested_mailboxes("personal") == [MAILBOX_PERSONAL]


def test_mailbox_configured_needs_address_and_password():
    assert mailbox_configured(BOTH_ENV, "personal")
    assert mailbox_configured(BOTH_ENV, "professional")
    assert not mailbox_configured({"GMAIL_ADDRESS": "me@example.com"}, "personal")
    missing_work = dict(BOTH_ENV)
    missing_work.pop("GMAIL_PROFESSIONAL_APP_PASSWORD")
    assert mailbox_configured(missing_work, "personal")
    assert not mailbox_configured(missing_work, "professional")


def test_list_configured_skips_missing_account():
    env = {
        "GMAIL_ADDRESS": "me@example.com",
        "GMAIL_APP_PASSWORD": PERSONAL_PW,
    }
    assert list_configured_mailboxes(env) == [MAILBOX_PERSONAL]


def test_pick_draft_mailbox_requires_flag_when_both_exist():
    with pytest.raises(MailboxError, match="required"):
        pick_draft_mailbox(BOTH_ENV, None)
    assert pick_draft_mailbox(BOTH_ENV, "professional") == MAILBOX_PROFESSIONAL


def test_pick_draft_mailbox_uses_only_configured():
    env = {
        "GMAIL_PROFESSIONAL_ADDRESS": "work@example.com",
        "GMAIL_PROFESSIONAL_APP_PASSWORD": WORK_PW,
    }
    assert pick_draft_mailbox(env, None) == MAILBOX_PROFESSIONAL
    with pytest.raises(MailboxError, match="not configured"):
        pick_draft_mailbox(env, "personal")


def test_is_gmail_app_password_accepts_compact_and_spaced():
    assert is_gmail_app_password(PERSONAL_PW)
    assert is_gmail_app_password("abcd efgh ijkl mnop")
    assert not is_gmail_app_password("abcde fghijkl mnop")
    assert not is_gmail_app_password("Abcdefghijklmnop")
    assert not is_gmail_app_password("abcdefghijklmno")  # 15
    assert not is_gmail_app_password("abcdEfghijkl@no1")
    assert not is_gmail_app_password("")


def test_require_app_password_rejects_without_leaking_secret():
    env = {"GMAIL_APP_PASSWORD": "not-an-app-password"}
    with pytest.raises(MailboxError, match="16-letter Google app password") as exc:
        require_app_password(env, "personal")
    assert "not-an-app-password" not in str(exc.value)
    require_app_password({"GMAIL_APP_PASSWORD": PERSONAL_PW}, "personal")
