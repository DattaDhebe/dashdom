"""Shared, sanitized failures and per-query work limits for CDP locators."""


UNDEFINED = object()


class LocatorError(Exception):
    """Only fixed messages may be sent back to the client."""


def require(condition, message="Unsupported locator operation"):
    if not condition:
        raise LocatorError(message)


class Work:
    def __init__(self):
        self.xpath = 250_000
        self.regex = 1_000_000
