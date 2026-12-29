"""Blind listening tests. The program hides which version is which."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from math import comb


@dataclass
class Trial:
    x_is_enhanced: bool
    answer_enhanced: bool | None = None

    @property
    def correct(self) -> bool | None:
        return None if self.answer_enhanced is None else self.answer_enhanced == self.x_is_enhanced


@dataclass
class AbxTest:
    """Listener hears A (original), B (enhanced) and X, and says which one X is.

    ``p_value`` is the chance of doing at least this well by guessing. Below
    0.05 the difference is considered audible. It says nothing about which
    version is better; ``PreferenceTest`` asks that.
    """

    rounds: int = 12
    trials: list[Trial] = field(default_factory=list)

    def next_trial(self) -> Trial:
        if self.trials and self.trials[-1].answer_enhanced is None:
            return self.trials[-1]
        if self.finished:
            raise ValueError("test finished")
        self.trials.append(Trial(bool(secrets.randbelow(2))))
        return self.trials[-1]

    def answer(self, enhanced: bool) -> bool:
        t = self.trials[-1]
        if t.answer_enhanced is not None:
            raise ValueError("already answered")
        t.answer_enhanced = enhanced
        return bool(t.correct)

    @property
    def done(self) -> int:
        return sum(t.answer_enhanced is not None for t in self.trials)

    @property
    def finished(self) -> bool:
        return self.done >= self.rounds

    @property
    def correct(self) -> int:
        return sum(bool(t.correct) for t in self.trials)

    @property
    def p_value(self) -> float:
        return binomial_tail(self.correct, self.done)


@dataclass
class PreferenceTest:
    """Two unlabelled versions per round; the listener picks the one that sounds better."""

    rounds: int = 12
    first_is_enhanced: list[bool] = field(default_factory=list)
    votes: list[bool | None] = field(default_factory=list)  # True: enhanced preferred, None: no preference

    def next_round(self) -> bool:
        if len(self.first_is_enhanced) == len(self.votes):
            if self.finished:
                raise ValueError("test finished")
            self.first_is_enhanced.append(bool(secrets.randbelow(2)))
        return self.first_is_enhanced[-1]

    def vote(self, first: bool | None) -> None:
        if len(self.first_is_enhanced) == len(self.votes):
            raise ValueError("no open round")
        self.votes.append(None if first is None else first == self.first_is_enhanced[-1])

    @property
    def done(self) -> int:
        return len(self.votes)

    @property
    def finished(self) -> bool:
        return self.done >= self.rounds

    @property
    def enhanced_wins(self) -> int:
        return sum(v is True for v in self.votes)

    @property
    def original_wins(self) -> int:
        return sum(v is False for v in self.votes)

    @property
    def p_value(self) -> float:
        """Two-sided sign test; rounds without a preference are left out."""
        n = self.enhanced_wins + self.original_wins
        return min(1.0, 2 * binomial_tail(max(self.enhanced_wins, self.original_wins), n))


def binomial_tail(k: int, n: int) -> float:
    """P(at least ``k`` of ``n`` right) when guessing."""
    return 1.0 if n == 0 else sum(comb(n, i) for i in range(k, n + 1)) / 2**n
