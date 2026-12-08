import io, os, re, shutil

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "gui", "theme.py")
shutil.copyfile(SRC, SRC + ".broken")

with io.open(SRC, "r", encoding="utf-8") as fh:
    text = fh.read()

start = text.index('_QSS = Template("""')
end = text.index('"""', start + len('_QSS = Template("""'))
head, qss, tail = text[:start], text[start:end], text[end:]

fixed = 0
lines = []
for line in qss.splitlines():
    stripped = line.rstrip()
    # The broken pass ended declarations with "." instead of ";".
    if stripped.endswith(".") and not stripped.endswith(".."):
        line = stripped[:-1] + ";"
        fixed += 1
    lines.append(line)
qss = "\n".join(lines)

# Properties Qt's stylesheet parser does not implement.
drop_props = ("text-transform", "letter-spacing")
kept = []
removed = 0
for line in qss.splitlines():
    if any(line.strip().startswith(p) for p in drop_props):
        removed += 1
        continue
    kept.append(line)
qss = "\n".join(kept)

# Missing qrc resources: drop the rules that point at them.
qss = re.sub(r"QTreeView::branch[^{]*\{\s*image: url\([^)]*\);\s*\}\n?", "", qss)
qss = re.sub(r"\s*titlebar-(close|normal)-icon: url\([^)]*\);", "", qss)
qss = qss.replace("    image: none;\n", "")

text = text[:start] + qss + text[end:]

with io.open(SRC, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(text)

print(f"terminators fixed: {fixed}, unsupported props removed: {removed}")
