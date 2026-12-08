import io, os, re, shutil

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "gui", "theme.py")
shutil.copyfile(SRC, SRC + ".pre_sync")

with io.open(SRC, "r", encoding="utf-8") as fh:
    text = fh.read()

# 1. Selectors that drifted from the widget object names actually in use.
renames = {
    "QLabel#activity_brand": "QLabel#brand_tile",
    "QPushButton#activity_button": "QPushButton#rail_button",
    "QFrame#inspector": "QFrame#right_sidebar",
    "QFrame#welcome_card": "QFrame#welcome_band",
}
for old, new in renames.items():
    text = text.replace(old, new)

# 2. Rail caption style, directly after the rail button block.
text = text.replace(
    """QPushButton#rail_button:checked:hover {
    background: $A_MED;
}""",
    """QPushButton#rail_button:checked:hover { background: $A_MED; }

QLabel#rail_label {
    color: $TEXT3;
    font-size: 9px;
    background: transparent;
}""",
)

# 3. Empty states: one quiet, consistent treatment for pools, tree, inspector.
text = text.replace(
    """/* ── empty states ─────────────────────────────────────────────── */""",
    """/* ── empty states ─────────────────────────────────────────────── */
QLabel#pool_empty, QLabel#tree_empty, QLabel#inspector_empty {
    color: $TEXT3;
    font-size: 12px;
    background: transparent;
    padding: 18px;
}
QFrame#bottom_header {
    background: $BG2;
    border: none;
    border-top: 1px solid $BORDER_SOFT;
}""",
)

# 4. Drop the dead card-set that no widget carries, keep the band + shortcut rail.
dead = """QFrame#welcome_band:hover {
    border-color: $ACCENT;
}
QLabel#welcome_card_title {
    color: $TEXT;
    font-family: '$FONT_DISPLAY';
    font-size: 14px;
    font-weight: 600;
}
QLabel#welcome_card_desc {
    color: $TEXT2;
    font-size: 11px;
}
QLabel#welcome_card_shortcut {
    color: $TEXT3;
    font-family: '$FONT_MONO';
    font-size: 10px;
    background: $BG4;
    padding: 2px 6px;
    border-radius: 4px;
}
"""
text = text.replace(dead, """QFrame#shortcut_rail {
    background: transparent;
    border: 1px solid $BORDER_SOFT;
    border-radius: 6px;
}
""")

with io.open(SRC, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(text)
print("theme synced")
