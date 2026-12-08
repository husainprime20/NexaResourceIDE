import io, os, shutil, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "gui", "main_pyside.py")
shutil.copyfile(SRC, SRC + ".bak3")

with io.open(SRC, "r", encoding="utf-8") as fh:
    text = fh.read()


def splice(text, start_marker, end_marker, frag_path):
    with io.open(os.path.join(ROOT, frag_path), "r", encoding="utf-8") as fh:
        frag = fh.read()
    if not frag.endswith("\n"):
        frag += "\n"
    start = text.index(start_marker)
    end = text.index(end_marker, start)
    print(f"{frag_path}: {end - start} chars -> {len(frag)}")
    return text[:start] + frag + "\n" + text[end:]


text = splice(
    text,
    "    def init_welcome_view(self):",
    "    def init_inspector_view(self):",
    "_welcome2.txt",
)

with io.open(SRC, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(text)
print("ok")
