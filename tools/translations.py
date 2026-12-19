# YouTube Explorer, a portable YouTube program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Translations: make the template and the .mo files, with Python alone (no extra package).

    python tools/translations.py         writes locale/ytexplorer.pot from the _("...") texts of the program,
                                         adds new texts to every locale/<lang>/LC_MESSAGES/ytexplorer.po
                                         (untranslated) and makes the .mo files the program reads
    python tools/translations.py check   only reports texts that a .po file lacks or that lose a {name}
"""

import ast
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCALE = ROOT / "locale"
DOMAIN = "ytexplorer"
SOURCES = sorted((ROOT / "ytx").rglob("*.py")) + [ROOT / "app.py"]


def extract():
    """The texts in the order they first appear, with their places and translator comments."""
    found = {}
    for path in SOURCES:
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        calls = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
                 and getattr(n.func, "id", None) == "_" and n.args and isinstance(n.args[0], ast.Constant)
                 and isinstance(n.args[0].value, str)]
        for call in sorted(calls, key=lambda c: (c.lineno, c.col_offset)):
            entry = found.setdefault(call.args[0].value, {"refs": [], "comment": ""})
            entry["refs"].append(f"{path.relative_to(ROOT).as_posix()}:{call.lineno}")
            index, comment = call.lineno - 2, []
            while index >= 0 and lines[index].strip().startswith("#"):
                comment.insert(0, lines[index].strip()[1:].strip())
                index -= 1
            text = " ".join(comment)
            if text.startswith("Translators:") and not entry["comment"]:
                entry["comment"] = text
    return found


def quote(text):
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
    if "\n" not in text:
        return f'"{text}"'
    parts = text.split("\n")
    return '""\n' + "\n".join(f'"{p}\\n"' for p in parts[:-1]) + (f'\n"{parts[-1]}"' if parts[-1] else "")


def readPo(path):
    """msgid -> msgstr of a .po file (the header has the empty msgid)."""
    entries, key, current = {}, None, None
    for raw in path.read_text(encoding="utf-8").splitlines() + [""]:
        line = raw.strip()
        if line.startswith("msgid "):
            key, current = "id", [line[6:]]
            msgid = None
        elif line.startswith("msgstr "):
            msgid = ast.literal_eval(" ".join(current))
            key, current = "str", [line[7:]]
        elif line.startswith('"') and current is not None:
            current.append(line)
        elif key == "str":
            entries[msgid] = ast.literal_eval(" ".join(current))
            key, current = None, None
    return entries


HEADER = ("Project-Id-Version: YouTube Explorer\\n\"\n\"MIME-Version: 1.0\\n\"\n"
          "\"Content-Type: text/plain; charset=UTF-8\\n\"\n\"Content-Transfer-Encoding: 8bit\\n")


def writePo(path, found, translations, language=""):
    out = ["# YouTube Explorer translation" + (f" ({language})" if language else " template"), "msgid \"\"",
           f"msgstr \"\"\n\"{HEADER}\"" + (f"\n\"Language: {language}\\n\"" if language else "")]
    for text, entry in found.items():
        out.append("")
        if entry["comment"]:
            out.append(f"#. {entry['comment']}")
        out.append("#: " + " ".join(entry["refs"]))
        out.append("msgid " + quote(text))
        out.append("msgstr " + quote(translations.get(text, "")))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def writeMo(path, translations):
    """The GNU .mo format that Python's gettext reads."""
    pairs = sorted((k, v) for k, v in translations.items() if v)
    pairs.insert(0, ("", "Content-Type: text/plain; charset=UTF-8\n"))
    pairs.sort()
    ids = b"".join(k.encode("utf-8") + b"\0" for k, _v in pairs)
    strs = b"".join(v.encode("utf-8") + b"\0" for _k, v in pairs)
    count = len(pairs)
    start = 7 * 4 + count * 16
    idTable, strTable, offset = [], [], 0
    for key, _v in pairs:
        length = len(key.encode("utf-8"))
        idTable += [length, start + offset]
        offset += length + 1
    base, offset = start + len(ids), 0
    for _k, value in pairs:
        length = len(value.encode("utf-8"))
        strTable += [length, base + offset]
        offset += length + 1
    data = struct.pack("Iiiiiii", 0x950412de, 0, count, 7 * 4, 7 * 4 + count * 8, 0, 0)
    data += struct.pack(f"{len(idTable)}i", *idTable) + struct.pack(f"{len(strTable)}i", *strTable) + ids + strs
    path.write_bytes(data)


def problems(found, translations):
    missing = [t for t in found if not translations.get(t)]
    names = re.compile(r"{\w*}")
    broken = [t for t in found if translations.get(t) and sorted(names.findall(t)) != sorted(names.findall(translations[t]))]
    return missing, broken


def main(argv):
    found = extract()
    failed = False
    pos = sorted(LOCALE.glob(f"*/LC_MESSAGES/{DOMAIN}.po"))
    if argv[1:] != ["check"]:
        writePo(LOCALE / f"{DOMAIN}.pot", found, {})
    for po in pos:
        language = po.parent.parent.name
        translations = {k: v for k, v in readPo(po).items() if k}
        missing, broken = problems(found, translations)
        print(f"{language}: {len(found) - len(missing)} of {len(found)} translated"
              + (f"; {len(broken)} lose a {{name}}: {broken[:3]}" if broken else ""))
        failed = failed or bool(broken)
        if argv[1:] != ["check"]:
            writePo(po, found, translations, language)
            writeMo(po.with_suffix(".mo"), {k: v for k, v in translations.items() if k in found and k not in broken})
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
