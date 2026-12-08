import io, os, shutil

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "gui", "main_pyside.py")
shutil.copyfile(SRC, SRC + ".bak2")

with io.open(SRC, "r", encoding="utf-8") as fh:
    text = fh.read()

with io.open(os.path.join(ROOT, "_new_cards.txt"), "r", encoding="utf-8") as fh:
    frag = fh.read()

start = text.index("class ActionCard(QFrame):")
end = text.index("# ─── Main Window")
print("replacing", end - start, "chars")
text = text[:start] + frag + text[end:]

with io.open(SRC, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(text)
print("ok")
