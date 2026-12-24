# Contributing

## Before you open a pull request
1. Run the tests: `python -m pytest`. Every test must pass, and none may be skipped or deleted to get a pass.
2. Run the scan: `python scripts/public_scan.py . --history`. It must report no problems.
3. Keep line endings as LF (the repository sets this in `.gitattributes`).
4. Write docs in short, plain sentences. No em dashes.

## Personal data
Do not put real personal data in issues, tests, examples or screenshots. That includes real names, addresses, phone numbers, email addresses, keys, bot tokens, chat IDs, and screenshots that show a real account. Use `example.com`, made-up names and fake keys built in the test code.

## Tests
- Tests must not read a real `.env`, the Hermes folder, or a real account.
- Use the fakes in `tests/unit/test_setup.py` and `tests/unit/test_ops.py` as the pattern for commands and network calls.
