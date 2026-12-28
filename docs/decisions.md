# Decisions

- **Python for admin scripts.** One language for the runtime, setup and admin code, with argument lists instead of shell strings. This works the same on Windows, macOS and Linux.
- **Settings outside the repository.** `assistant.toml` lives in the Hermes home, so names and time zones are never committed.
- **Free models by default.** A paid model needs a typed phrase. The guard refuses router aliases and models without tool calling or a 64K context.
- **No sending.** The assistant saves drafts. The person sends them.
- **Keys in each profile's `.env`.** One key per person is allowed, so one can be revoked alone.
- **Board on the tailnet only.** `tailscale serve` is used, and funnel is never used. The board has no public address.
- **Two people, one account, stated plainly.** Files are separate per person. The operating system account is shared, and the docs say so.
- **Times in each person's zone.** Scheduled jobs and digests use the person's time zone. Adding hours is done as real elapsed time, so daylight saving changes do not skip or repeat an hour.
- **Context keeper off by default.** It clears chats, and a note writer gets chat text without a request each time. Both need a clear yes, so existing installs do not change.
- **You choose the note writer.** Any tool can be used, and the docs say which ones cannot be fully limited. The order is first writer, second writer, plain extract, so a chat is saved before it is cleared.
- **Setup can be run again.** Each section saves after it finishes, and every file change keeps a backup.
- **Tests with fakes.** Commands, network calls and services are replaced by fakes, so the suite never starts a real bot or changes a real computer.
- **Verification is named.** Anything that only a real install can check is marked "Verified on deployment" rather than called tested.
