import io, os, shutil, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "gui", "main_pyside.py")

shutil.copyfile(SRC, SRC + ".bak")

with io.open(SRC, "r", encoding="utf-8") as fh:
    text = fh.read()


def splice(text, start_marker, end_marker, frag_path):
    with io.open(frag_path, "r", encoding="utf-8") as fh:
        frag = fh.read()
    if not frag.endswith("\n"):
        frag += "\n"
    start = text.index(start_marker)
    end = text.index(end_marker, start)
    print(f"{os.path.basename(frag_path)}: replacing {end - start} chars")
    return text[:start] + frag + "\n" + text[end:]


jobs = [
    ("    def init_ui(self):", "    def showEvent(self, event):", "_new_init_ui.txt"),
    ("    def init_welcome_view(self):", "    def init_inspector_view(self):", "_new_welcome.txt"),
    ("    def apply_global_styles(self):", "    def on_resource_context_menu(self, pos):", "_new_styles.txt"),
    ("    def init_toolbar(self):", "    # -- Feature Tab Initializers --", "_new_toolbar.txt"),
]

# end marker for init_toolbar uses an em-dash section comment; fix per marker text
end_marker = None
for line in text.splitlines():
    if "Feature Tab Initializers" in line:
        end_marker = line + "\n"
        break
jobs[3] = ("    def init_toolbar(self):", end_marker, "_new_toolbar.txt")

for start, end, frag in jobs:
    text = splice(text, start, end, os.path.join(ROOT, frag))

with io.open(SRC, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(text)

print("done")
