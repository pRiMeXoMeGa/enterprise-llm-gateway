"""A short device name for the device list, made from the browser's own description (its User-Agent).

Only the browser and the system, such as "Firefox · Windows": enough to recognise a device, and nothing that
identifies the person. Product names are not translated, so the name needs no language file. An unknown
description gives no name, and the website shows its own words for that.
"""

import re

# The first match wins, so browsers built on another one come before it: Edge and Opera say "Chrome" too.
_BROWSERS = [
    ("Edge", re.compile(r"\bEdg(e|A|iOS)?/")),
    ("Opera", re.compile(r"\b(OPR|OPT)/")),
    ("Samsung Internet", re.compile(r"\bSamsungBrowser/")),
    ("Firefox", re.compile(r"\b(Firefox|FxiOS)/")),
    ("Chrome", re.compile(r"\b(Chrome|CriOS)/")),
    ("Safari", re.compile(r"\bVersion/[\d.]+.*\bSafari/")),
]
_SYSTEMS = [
    ("iPhone", re.compile(r"\biPhone\b")),
    ("iPad", re.compile(r"\biPad\b")),
    ("Android", re.compile(r"\bAndroid\b")),
    ("ChromeOS", re.compile(r"\bCrOS\b")),
    ("Windows", re.compile(r"\bWindows\b")),
    ("macOS", re.compile(r"\bMac OS X\b|\bMacintosh\b")),
    ("Linux", re.compile(r"\bLinux\b")),
]


def device_name(user_agent: str | None) -> str | None:
    if not user_agent:
        return None
    agent = user_agent[:500]
    browser = next((name for name, pattern in _BROWSERS if pattern.search(agent)), None)
    system = next((name for name, pattern in _SYSTEMS if pattern.search(agent)), None)
    if browser is None or system is None:
        return None
    return f"{browser} · {system}"
