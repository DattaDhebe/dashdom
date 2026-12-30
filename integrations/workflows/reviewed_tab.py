"""Human approval for a fixed local SDK tab. Keep the tab and approver private."""
from dataclasses import dataclass
import re
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit


class ApprovalError(RuntimeError):
    """Fixed outcome codes. Never interpret an uncertain click as safe to repeat."""


@dataclass(frozen=True)
class Button:
    page: str
    label: str
    consequence: str

    def __post_init__(self):
        if not all(type(v) is str and v.isprintable() and v.strip() == v and v
                   for v in (self.page, self.label, self.consequence)):
            raise ValueError("Invalid approval policy")
        url = urlsplit(self.page)
        if (not self.page.isascii() or len(self.page) > 2048 or not url.hostname
                or url.username is not None or url.password is not None
                or any(c in self.page for c in "?#\\ ") or url.port == 0
                or not (url.scheme == "https" or
                        (url.scheme == "http" and url.hostname == "127.0.0.1"))
                or len(self.label.encode()) > 256 or len(self.consequence.encode()) > 512):
            raise ValueError("Invalid approval policy")


@dataclass(frozen=True)
class Review:
    """The host should display every field in a trusted, escaped prompt."""
    actor: str
    action_id: str
    slot: str
    page: str
    label: str
    consequence: str
    revision: int


def _valid(value):
    return type(value) is str and re.fullmatch("[a-z][a-z0-9_-]{0,31}", value)


class ReviewedTab:
    """One process, one trusted host and one tab. No retries or shared credentials."""

    def __init__(self, tab, *, actors, buttons, ask_human, ttl_seconds=60, clock=monotonic):
        if (type(actors) not in (list, tuple) or not 1 <= len(actors) <= 32
                or not all(map(_valid, actors)) or type(buttons) is not dict
                or not 1 <= len(buttons) <= 32 or not all(map(_valid, buttons))
                or not all(type(b) is Button for b in buttons.values())
                or not callable(ask_human) or not callable(clock)
                or type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 120):
            raise ValueError("Invalid approval policy")
        self._tab = tab
        self._buttons = buttons.copy()
        self._actors = frozenset(actors)
        self._ask = ask_human
        self._ttl = ttl_seconds
        self._clock = clock
        self._seen = set()
        self._busy = Lock()

    def _inspect(self, button):
        try:
            page = self._tab.call("dashdom_controls", role="button", name=button.label, limit=2)
            control, = page["controls"]
            rev = page["revision"]
            ref = control["reference"]
            if (page["url"] == button.page and type(page["total"]) is int and page["total"] == 1
                    and page["next_offset"] is None and type(rev) is int and 1 <= rev < 2**53
                    and type(ref) is str and 1 <= len(ref) <= 128 and control["role"] == "button"
                    and control["name"] == button.label and control["disabled"] is False):
                return rev, ref
        except Exception:
            pass
        raise ApprovalError("unavailable")

    def request(self, actor, action_id, slot):
        """Request one operator-defined button. Only the host supplies the actor."""
        if (not _valid(actor) or actor not in self._actors or not _valid(slot)
                or slot not in self._buttons or not _valid(action_id)):
            raise ApprovalError("forbidden")
        if not self._busy.acquire(blocking=False):
            raise ApprovalError("busy")
        try:
            if action_id in self._seen:
                raise ApprovalError("duplicate")
            if len(self._seen) >= 1024:
                raise ApprovalError("capacity")
            self._seen.add(action_id)
            button = self._buttons[slot]
            expected = self._inspect(button)
            prompt = Review(actor, action_id, slot, button.page, button.label,
                            button.consequence, expected[0])
            deadline = self._clock() + self._ttl
            try:
                approved = self._ask(prompt)
            except Exception:
                raise ApprovalError("review_failed") from None
            if approved is not True:
                raise ApprovalError("denied")
            if not self._clock() < deadline:
                raise ApprovalError("expired")
            if self._inspect(button) != expected:
                raise ApprovalError("changed")
            if not self._clock() < deadline:
                raise ApprovalError("expired")
            try:
                return self._tab.click_once(action_id, "button", button.label,
                                            revision=expected[0])
            except Exception:
                raise ApprovalError("unconfirmed") from None
        finally:
            self._busy.release()
