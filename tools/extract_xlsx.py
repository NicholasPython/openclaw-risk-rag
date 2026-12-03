#!/usr/bin/env python3
"""Extract xlsx sheet text via zipfile+XML (no openpyxl dependency)."""
import sys, re, html, zipfile
from pathlib import Path

src = Path(sys.argv[1])
out = Path(sys.argv[2])

with zipfile.ZipFile(src) as z:
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        s = z.read("xl/sharedStrings.xml").decode("utf-8", errors="replace")
        for si in re.findall(r"<si>(.*?)</si>", s, re.S):
            text = "".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S))
            shared.append(html.unescape(text))
    lines = []
    sheets = sorted([n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)])
    for sh in sheets:
        lines.append(f"## Sheet: {Path(sh).stem}")
        xml = z.read(sh).decode("utf-8", errors="replace")
        for row in re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S):
            cells = []
            for c in re.findall(r"<c\b([^>]*)>(.*?)</c>", row, re.S):
                attrs, body = c
                m = re.search(r'r="([A-Z]+)\d+"', attrs)
                addr = m.group(1) if m else ""
                t = re.search(r't="([^"]+)"', attrs)
                typ = t.group(1) if t else "n"
                v = re.search(r"<v>(.*?)</v>", body, re.S)
                raw = v.group(1) if v else ""
                if typ == "s" and raw.isdigit():
                    val = shared[int(raw)] if int(raw) < len(shared) else raw
                elif typ == "inlineStr":
                    val = "".join(re.findall(r"<t[^>]*>(.*?)</t>", body, re.S))
                else:
                    val = raw
                val = html.unescape(str(val)).strip()
                if val:
                    cells.append(f"{addr}={val}")
            if cells:
                lines.append(" | ".join(cells))

text = "\n".join(lines)
out.write_text(text, encoding="utf-8")
print(f"[OK] {out} | {len(text)} chars | {len(lines)} lines")
