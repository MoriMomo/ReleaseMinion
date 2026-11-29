"""Inline per-fix review for ``releaseminion check``: y / n / a(ll remaining) / q(uit).

Used as the ``confirm`` function of the approval callback, so every write still
goes through OpenMinion's ``approval_callback`` (or the same callback in the
direct fallback). ``a`` can only be answered at a prompt, i.e. after at least
one diff has been shown.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import typer
from rich.console import Console

_QUESTION = "Apply this fix? [y]es / [n]o / [a]ll remaining / [q]uit"


@dataclass
class ReviewState:
    all_approved: bool = False
    quit: bool = False
    shown: int = 0


@dataclass
class InlineReview:
    console: Console
    prompt_fn: Callable[[str], str] = typer.prompt
    state: ReviewState = field(default_factory=ReviewState)

    def __call__(self, diff: str) -> bool:
        if self.state.quit:
            return False
        self.state.shown += 1
        self.console.rule(f"Fix {self.state.shown}")
        self.console.print(diff, markup=False, highlight=False)
        if self.state.all_approved:
            return True
        while True:
            answer = str(self.prompt_fn(_QUESTION)).strip().lower()[:1]
            if answer == "y":
                return True
            if answer == "n":
                return False
            if answer == "a":
                self.state.all_approved = True
                return True
            if answer == "q":
                self.state.quit = True
                return False
            self.console.print("Please answer y, n, a or q.")
