import print_env


def test_print_env_writes_value_without_newline(monkeypatch, capsys):
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcdefghijklmnop")
    assert print_env.main(["GMAIL_APP_PASSWORD"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "abcdefghijklmnop"
    assert captured.err == ""


def test_print_env_missing_key(monkeypatch, capsys):
    monkeypatch.delenv("MISSING_MAIL_KEY", raising=False)
    assert print_env.main(["MISSING_MAIL_KEY"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "MISSING_MAIL_KEY is not set" in captured.err
    assert captured.err.count("\n") == 1


def test_print_env_requires_one_key(capsys):
    assert print_env.main([]) == 2
    assert "usage" in capsys.readouterr().err
