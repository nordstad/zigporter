"""Patch the top-level url/sha256 of the Homebrew formula for a released version.

Usage: update_formula.py <version> <formula-path>

Only the header (everything before the first `resource` block) is touched, so the
resource stanzas keep their own urls and checksums.
"""

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

version = sys.argv[1].lstrip("v")
formula = sys.argv[2]

for attempt in range(1, 7):
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/zigporter/{version}/json") as r:
            data = json.load(r)
        break
    except Exception as exc:  # PyPI can lag right after publishing
        if attempt == 6:
            raise
        print(f"PyPI fetch failed ({exc}); retry {attempt}/5 in 10s")
        time.sleep(10)

tarball = next(f for f in data["urls"] if f["url"].endswith(".tar.gz"))
url, sha256 = tarball["url"], tarball["digests"]["sha256"]

text = Path(formula).read_text()
split = text.index("\n  resource ")
header, rest = text[:split], text[split:]
header, n_url = re.subn(
    r'url "https://files\.pythonhosted\.org/[^"]+"', f'url "{url}"', header, count=1
)
header, n_sha = re.subn(r'sha256 "[0-9a-f]+"', f'sha256 "{sha256}"', header, count=1)
if not (n_url and n_sha):
    sys.exit("top-level url/sha256 not found in formula header")
text = header + rest

# Guard: a global rewrite (the old sed bug) leaves every resource with the same checksum.
if len(set(re.findall(r'sha256 "([0-9a-f]+)"', text))) < 2:
    sys.exit("formula has fewer than 2 distinct sha256 values; refusing to write it")

Path(formula).write_text(text)
print(f"Updated top-level url/sha256 for v{version}")
