"""Questions for the setup flow. Secrets use a hidden prompt and are never echoed or stored here."""

from __future__ import annotations

import getpass
import sys
from typing import Any, Callable


class NoTerminal(RuntimeError):
    """A secret is needed but no person is at the terminal."""


class Prompter:
    def __init__(
        self,
        interactive: bool | None = None,
        input_fn: Callable[[str], str] = input,
        secret_fn: Callable[[str], str] = getpass.getpass,
        out: Callable[[str], Any] = print,
    ):
        self.interactive = sys.stdin.isatty() if interactive is None else interactive
        self._input = input_fn
        self._secret = secret_fn
        self.out = out
        self.last_question = ""

    def say(self, text: str = "") -> None:
        self.out(text)

    def ask(
        self,
        question: str,
        default: str | None = None,
        check: Callable[[str], str | None] | None = None,
        optional: bool = False,
    ) -> str:
        self.last_question = question
        suffix = f" [{default}]" if default else ""
        while True:
            value = self._input(f"{question}{suffix}: ").strip() or (default or "")
            if not value and optional:
                return ""
            if not value:
                self.say("An answer is needed.")
                continue
            problem = check(value) if check else None
            if problem:
                self.say(problem)
                continue
            return value

    def choose(self, question: str, options: list[tuple[str, str]], default: str) -> str:
        self.last_question = question
        self.say(question)
        for number, (_, label) in enumerate(options, 1):
            self.say(f"  {number}. {label}")
        default_number = next(n for n, (value, _) in enumerate(options, 1) if value == default)
        while True:
            raw = self._input(f"Choose a number [{default_number}]: ").strip()
            if not raw:
                return default
            if raw.isdigit() and 1 <= int(raw) <= len(options):
                return options[int(raw) - 1][0]
            self.say("Type a number from the list.")

    def confirm(self, question: str, default: bool = False) -> bool:
        self.last_question = question
        hint = "[Y/n]" if default else "[y/N]"
        while True:
            raw = self._input(f"{question} {hint}: ").strip().lower()
            if not raw:
                return default
            if raw in ("y", "yes"):
                return True
            if raw in ("n", "no"):
                return False
            self.say("Answer y or n.")

    def secret(self, question: str) -> str:
        self.last_question = question
        if not self.interactive:
            raise NoTerminal(question)
        return self._secret(f"{question}: ").strip()
