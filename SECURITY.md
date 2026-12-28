# Security

## Report a problem
Use GitHub's private vulnerability reporting: open the **Security** tab of this repository and choose **Report a vulnerability**. Do not open a public issue for a security problem.

## Where keys live
- Each person's keys are in that person's profile `.env` file, written by setup with owner-only permissions.
- Keys are never stored in `assistant.toml`, in the repository, or in setup state.
- Setup backs up an old `.env` next to it, with the same permissions. Delete backups you no longer need.

## What the assistant can reach
- Telegram: receives messages from the user IDs you list, and sends replies.
- Gmail over IMAP: reads mail to answer questions, and saves drafts. It has no send code.
- Google Calendar: the `calendar.events` permission only.
- The board: listens on 127.0.0.1 and is published only through `tailscale serve`, never `tailscale funnel`. Every request must carry a valid Telegram sign-in.
- The model provider you choose: receives the text of each conversation, including mail text it reads.
- Claude Code or Cursor, if you turn on overflow: runs with a fixed set of tools, and never with flags that skip permission checks.
- A note writer, if you turn on the context keeper and choose one: receives the text of a chat, which can include mail text, when the chat is saved or compressed. It is called without a request each time. Claude Code runs with no tools. Cursor, Antigravity and other tools keep some abilities of their own, so text in a mail could try to steer them. They run in an empty temporary folder without the bot token or mail passwords.

## Known limits
- Saved chat notes are plain files in each profile's `workspace/conversations/` folder.
- Two people on one computer share one operating system account. Their files are separate, but this is not a security boundary.
- The assistant does not run when the computer is asleep or signed out.
