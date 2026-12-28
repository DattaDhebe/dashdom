"""Boolean searches with a small Thompson NFA. Never compile caller input as Python regex."""

import re

from locator_limits import Work, require


def supported(condition):
    require(condition, "Unsupported regular expression")


def word(ch):
    return ch == "_" or ch.isascii() and ch.isalnum()


LINES = "\n\r\u2028\u2029"
CATEGORIES = {"d": lambda ch: "0" <= ch <= "9", "w": word,
              "s": lambda ch: ch in "\t\n\v\f\r \xa0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff"
              or "\u2000" <= ch <= "\u200a"}


class Pattern:
    """A finite program with assertions, consuming edges and epsilon splits."""

    def __init__(self, source, flags="", work=None):
        supported(isinstance(source, str) and len(source) <= 256)
        supported(isinstance(flags, str) and len(flags) == len(set(flags)) and set(flags) <= set("imsu"))
        self.flags = flags
        self.work = work or Work()
        self.source = source
        self.at = 0
        self.code = [("accept", None, None)]
        self.compile_limit = 2048
        self.start = self.compile(self.parse(0), 0)
        supported(self.at == len(source))

    def take(self, token):
        if self.source.startswith(token, self.at):
            self.at += len(token)
            return True
        return False

    def char(self):
        supported(self.at < len(self.source))
        self.at += 1
        return self.source[self.at - 1]

    def unit(self):
        if not self.take("\\"):
            return self.char()
        ch = self.char()
        if ch.lower() in CATEGORIES:
            test = CATEGORIES[ch.lower()]
            return test if ch.islower() else lambda c: not test(c)
        if ch in "nrtfv":
            return dict(n="\n", r="\r", t="\t", f="\f", v="\v")[ch]
        supported(ch in r"./-*+?^$[]{}()|\ ")
        return ch

    def literal(self, item):
        if callable(item):
            return item
        if "i" in self.flags:
            return lambda c: c.casefold() == item.casefold()
        return lambda c: c == item

    def charset(self):
        negative = self.take("^")
        checks = []
        while not self.take("]"):
            first = self.unit()
            if not self.source.startswith("-]", self.at) and self.take("-"):
                last = self.unit()
                supported(isinstance(first, str) and isinstance(last, str) and first <= last)
                if "i" in self.flags:
                    checks.append(lambda c, a=first, b=last: a <= c <= b or a <= c.swapcase() <= b)
                else:
                    checks.append(lambda c, a=first, b=last: a <= c <= b)
            else:
                checks.append(self.literal(first))
            supported(len(checks) <= 24)
        return lambda c: any(check(c) for check in checks) != negative

    def atom(self, depth):
        if self.take("("):
            self.take("?:")
            group = self.parse(depth + 1)
            supported(self.take(")"))
            return group
        for mark in ("^", "$", r"\b", r"\B"):
            if self.take(mark):
                return ("assert", mark)
        if self.take("."):
            return ("test", lambda c: "s" in self.flags or c not in LINES)
        if self.take("["):
            return ("test", self.charset())
        supported(self.source[self.at] not in "*?+{}]")
        return ("test", self.literal(self.unit()))

    def parse(self, depth):
        supported(depth <= 12)
        alternatives = []
        while True:
            sequence = []
            while self.at < len(self.source) and self.source[self.at] not in ")|":
                atom = self.atom(depth)
                if self.take("*"):
                    limits = (0, None)
                elif self.take("+"):
                    limits = (1, None)
                elif self.take("?"):
                    limits = (0, 1)
                elif self.take("{"):
                    bounds = re.match(r"([0-9]{1,2})(,([0-9]{0,2}))?\}", self.source[self.at:])
                    supported(bounds)
                    self.at += bounds.end()
                    low = int(bounds[1])
                    high = low if not bounds[2] else int(bounds[3]) if bounds[3] else None
                    supported(low <= 64 and (high is None or low <= high <= 64))
                    limits = (low, high)
                else:
                    sequence.append(atom)
                    continue
                supported(atom[0] != "assert")
                self.take("?")  # Greediness cannot affect a boolean search.
                sequence.append(("repeat", atom, *limits))
            alternatives.append(("sequence", sequence))
            if not self.take("|"):
                return ("choice", alternatives)

    def emit(self, op, a, b):
        supported(len(self.code) < 384)
        self.code.append((op, a, b))
        return len(self.code) - 1

    def compile(self, node, next_pc):
        # Also bound compilation of repeats containing only empty alternatives.
        self.compile_limit -= 1
        supported(self.compile_limit >= 0)
        self.work.regex -= 1
        require(self.work.regex >= 0, "Regular expression work limit exceeded")
        op, item = node[:2]
        pc = next_pc
        if op == "sequence":
            for child in reversed(item):
                pc = self.compile(child, pc)
        elif op == "choice":
            pc = self.compile(item[0], next_pc)
            for other in item[1:]:
                pc = self.emit("split", pc, self.compile(other, next_pc))
        elif op == "repeat":
            low, high = node[2:]
            if high is None:
                pc = self.emit("split", None, pc)
                self.code[pc] = ("split", self.compile(item, pc), next_pc)
            else:
                for _ in range(high - low):
                    pc = self.emit("split", self.compile(item, pc), pc)
            for _ in range(low):
                pc = self.compile(item, pc)
        else:
            pc = self.emit(op, item, pc)
        return pc

    def assertion(self, mark, before, after):
        if mark == "^":
            return not before or "m" in self.flags and before in LINES
        if mark == "$":
            return not after or "m" in self.flags and after in LINES
        return (word(before) != word(after)) == (mark == r"\b")

    def search(self, value):
        supported(isinstance(value, str) and len(value) <= 16384)
        active = []
        for pos in range(len(value) + 1):
            before, after = value[max(0, pos - 1):pos], value[pos:pos + 1]
            active.append(self.start)
            seen, following = set(), []
            while active:
                pc = active.pop()
                if pc in seen:
                    continue
                seen.add(pc)
                self.work.regex -= 1
                require(self.work.regex >= 0, "Regular expression work limit exceeded")
                op, a, b = self.code[pc]
                if op == "accept":
                    return True
                if op == "split":
                    active.extend((a, b))
                elif op == "assert":
                    if self.assertion(a, before, after):
                        active.append(b)
                elif after and a(after):
                    following.append(b)
            active = following
        return False
