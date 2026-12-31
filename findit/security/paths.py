"""Validate display filenames. Disk names come from the service."""

from pathlib import PureWindowsPath
import re
import unicodedata


def file_label(name: str) -> tuple[str, str]:
    name = unicodedata.normalize("NFC", name)
    if not 1 <= len(name) <= 160 or name != name.strip(" ."):
        raise ValueError("invalid_filename")
    if any(char in name for char in '<>:"/\\|?*') or any(unicodedata.category(char).startswith("C") for char in name):
        raise ValueError("invalid_filename")
    path = PureWindowsPath(name)
    stem = name.partition(".")[0].rstrip(" ").casefold()
    if path.is_reserved() or re.fullmatch(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])", stem):
        raise ValueError("invalid_filename")
    return name, path.suffix.casefold().lstrip(".")
