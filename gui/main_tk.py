import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import os
import sys

# NexaResource IDE — legacy Tkinter prototype (use gui/main_pyside.py for the full IDE)
class NexaResourceTkApp:
    def __init__(self, root):
        self.root = root
        self.root.title("NexaResource IDE — Qt Resource Workbench (Tkinter)")
        self.root.geometry("800x600")
        self.file_path = None
        self.qres_data = None
        self.init_ui()

    def init_ui(self):
        # Three panes using frames
        self.left_frame = ttk.Frame(self.root)
        self.left_frame.pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=5)

        self.tree_label = ttk.Label(self.left_frame, text="Project Tree")
        self.tree_label.pack(anchor='w')
        self.tree = tk.Treeview(self.left_frame, columns=("info",), show="tree headings")
        self.tree.heading("#0", text="Name")
        self.tree.heading("info", text="Info")
        self.tree.pack(fill=tk.BOTH, expand=True, pady=5)

        self.tree.insert("", "end", text="Qt Binary", values=("Select file to scan", ""))

        self.editor_frame = ttk.Frame(self.root)
        self.editor_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5, pady=5)
        self.editor_label = ttk.Label(self.editor_frame, text="Resource Editor")
        self.editor_label.pack(anchor='w')
        self.editor = tk.Text(self.editor_frame)
        self.editor.pack(fill=tk.BOTH, expand=True, pady=5)

        self.inspector_frame = ttk.Frame(self.root)
        self.inspector_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=5, pady=5)
        self.inspector_label = ttk.Label(self.inspector_frame, text="Inspector")
        self.inspector_label.pack(anchor='w')
        self.inspector = tk.Text(self.inspector_frame)
        self.inspector.pack(fill=tk.BOTH, expand=True, pady=5)

        # Status bar
        self.status_var = tk.StringVar()
        self.status_var.set("Ready")
        ttk.Label(self.root, textvariable=self.status_var).pack(side=tk.BOTTOM, fill=tk.X)

        # Buttons
        btn_frame = ttk.Frame(self.root)
        btn_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=5, pady=5)
        ttk.Button(btn_frame, text="Open Qt Binary", command=self.open_file).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="Export Resources", command=self.export_resources).pack(side=tk.LEFT, padx=2)

    def open_file(self):
        file_path = filedialog.askopenfilename(
            title="Open Qt Binary",
            filetypes=[("Executables", "*.exe *.dll *.bin")],
            initialdir=os.path.expanduser("~/")

        )
        if not file_path:
            return
        self.status_var.set(f"Scanning {file_path}...")
        self.root.update()
        # Mock scan using core.binary (import without venv path injection)
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("core.binary", os.path.join(os.path.dirname(__file__), "..", "core", "binary.py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.qres_data = module.find_qres_in_pe(file_path)
        except Exception as e:
            self.qres_data = None
            messagebox.showerror("Scan Error", f"Failed to scan: {e}")
            self.status_var.set("Scan failed")
            return
        if self.qres_data:
            self.status_var.set("Found Qt resources")
            self.populate_tree()
            self.show_info()
        else:
            self.status_var.set("No Qt resources found")
            self.tree.delete(*self.tree.get_children())
            self.tree.insert("", "end", text="No Qt Resources Found", values=("", ""))
            self.editor.delete(1.0, tk.END)
            self.inspector.delete(1.0, tk.END)

    def populate_tree(self):
        self.tree.delete(*self.tree.get_children())
        if self.qres_data:
            root_item = self.tree.insert("", "end", text="Qt Resources", values=("Section: " + self.qres_data['section'], ""))
            for i in range(3):
                self.tree.insert(root_item, "end", text=f"Resource {i+1}", values=("", ""))

    def show_info(self):
        if not self.qres_data:
            return
        info = f"Absolute offset: 0x{self.qres_data['absolute_offset']:x}\n"
        info += f"Section offset: 0x{self.qres_data['section_offset']:x}\n"
        info += f"Section size: 0x{self.qres_data['section_size']:x}\n"
        self.inspector.delete(1.0, tk.END)
        self.inspector.insert(tk.END, info)
        # Show raw bytes preview
        try:
            with open(self.file_path, 'rb') as f:
                f.seek(self.qres_data['absolute_offset'])
                blob = f.read(64)
            self.editor.delete(1.0, tk.END)
            self.editor.insert(tk.END, f"Raw hex:\n{blob.hex()}\n\nBinary dump:\n{blob}")
        except Exception as e:
            self.editor.delete(1.0, tk.END)
            self.editor.insert(tk.END, f"Error reading data: {e}")

    def export_resources(self):
        if not self.qres_data:
            return
        save_path = filedialog.askdirectory(title="Export to folder")
        if not save_path:
            return
        try:
            with open(self.file_path, 'rb') as f:
                f.seek(self.qres_data['absolute_offset'])
                blob = f.read(4096)
            with open(os.path.join(save_path, "qt_resources.qres"), 'wb') as out:
                out.write(blob)
            self.status_var.set(f"Exported to {save_path}")
        except Exception as e:
            self.status_var.set(f"Export failed: {e}")

if __name__ == "__main__":
    root = tk.Tk()
    app = NexaResourceTkApp(root)
    root.mainloop()