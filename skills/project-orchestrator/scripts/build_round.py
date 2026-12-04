#!/usr/bin/env python3
"""Build a round / explore / plan page from its data (standard library only).

    py build_round.py --data round.js --out <pages>/<id>.html

round.js holds `const ROUND = { ... };` (plus any helper consts it uses, e.g.
sketch builders for explore rounds). The page itself is assets/round.html:
one fixed renderer, so every round looks and behaves the same. See
references/rounds.md for the ROUND fields.
"""
import argparse
import html
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "..", "assets", "round.html")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    with open(a.data, encoding="utf-8") as f:
        data = f.read().strip()
    if "const ROUND" not in data:
        sys.exit("the data file must define `const ROUND = { ... };`")
    if "</script" in data.lower():
        sys.exit("the data file must not contain </script>")
    with open(TEMPLATE, encoding="utf-8") as f:
        page = f.read()
    find = lambda k: (re.search(k + r'\s*:\s*"([^"]*)"', data) or [None, ""])[1]
    title = " · ".join(x for x in (find("project"), find("label")) if x) or "Project Orchestrator round"
    page = re.sub(r"<title>.*?</title>", f"<title>{html.escape(title)}</title>", page, count=1, flags=re.S)
    page = page.replace("/*__ROUND__*/", data, 1)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    print(a.out)


if __name__ == "__main__":
    main()
