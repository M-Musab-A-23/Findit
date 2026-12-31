"""Outbound document fetching is disabled in the local MVP."""


def fetch(*_args, **_kwargs):
    raise PermissionError("External document fetching is disabled")
