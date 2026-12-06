import tkinter as tk
import unittest

from sztrader.material import ICON_NAMES, MaterialButton, MaterialSurface, draw_icon
from sztrader.theme import COLORS, apply_theme


class MaterialWidgetTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        self.addCleanup(self.destroy_root)
        self.root.withdraw()
        apply_theme(self.root)

    def destroy_root(self):
        try:
            for timer in self.root.tk.call("after", "info"):
                self.root.after_cancel(timer)
            self.root.destroy()
        except tk.TclError:
            pass

    def test_surface_propagates_body_size_and_redraws_without_size_feedback(self):
        surface = MaterialSurface(self.root, color="#ffffff", background="#f8f7fc",
                                  radius=24, padding=(16, 12))
        surface.pack(anchor="nw")
        content = tk.Label(surface.body, text="Content drives the surface size", background="#ffffff")
        content.pack()
        self.root.update_idletasks()

        initial_size = (surface.winfo_reqwidth(), surface.winfo_reqheight())
        self.assertGreater(initial_size[0], content.winfo_reqwidth())
        self.assertGreater(initial_size[1], content.winfo_reqheight())
        self.assertEqual(surface.body.cget("background"), "#ffffff")

        surface.configure(width=420, height=160)
        surface.pack_propagate(False)
        self.root.geometry("500x300")
        self.root.deiconify()
        self.root.update()
        first_size = (surface.winfo_width(), surface.winfo_height())
        self.root.update()
        self.assertEqual(first_size, (surface.winfo_width(), surface.winfo_height()))
        self.assertEqual(surface._canvas.winfo_width(), surface.winfo_width())
        self.assertEqual(surface._canvas.winfo_height(), surface.winfo_height())

    def test_button_configuration_selection_disabled_and_invoke(self):
        calls = []
        button = MaterialButton(self.root, text="Scan", variant="nav", command=lambda: calls.append("scan"))
        button.pack()
        self.root.update_idletasks()
        short_width = button.winfo_reqwidth()
        button.configure(text="Read the auction", icon="auction")
        self.root.update_idletasks()
        self.assertGreater(button.winfo_reqwidth(), short_width)
        self.assertEqual(button.cget("text"), "Read the auction")
        self.assertIsNone(button.invoke())
        self.assertEqual(calls, ["scan"])

        button.state(["selected"])
        self.assertIn("selected", button.state())
        button.configure(state="disabled")
        self.assertEqual(button.cget("state"), "disabled")
        self.assertIn("disabled", button.state())
        self.assertIsNone(button.invoke())
        button.configure(state="normal")
        self.assertEqual(button.cget("state"), "normal")
        self.assertIn("selected", button.state())
        self.assertEqual(button.instate(["selected", "!disabled"]), True)

    def test_keyboard_activation_and_disabled_keyboard_suppression(self):
        calls = []
        button = MaterialButton(self.root, text="Run", command=lambda: calls.append("run"))
        button.pack()
        self.root.deiconify()
        button.focus_force()
        self.root.update()

        button.event_generate("<KeyPress-space>", keysym="space")
        button.event_generate("<KeyRelease-space>", keysym="space")
        self.assertEqual(calls, ["run"])
        button.event_generate("<KeyPress-Return>", keysym="Return")
        button.event_generate("<KeyRelease-Return>", keysym="Return")
        self.assertEqual(calls, ["run", "run"])

        button.configure(state="disabled")
        button.event_generate("<KeyPress-Return>", keysym="Return")
        button.event_generate("<KeyRelease-Return>", keysym="Return")
        self.assertEqual(calls, ["run", "run"])

    def test_icon_set_and_light_material_roles(self):
        canvas = tk.Canvas(self.root, width=300, height=50)
        canvas.pack()
        self.root.update_idletasks()
        for index, name in enumerate(sorted(ICON_NAMES)):
            self.assertTrue(draw_icon(canvas, name, index * 24, 4, size=18))
        self.assertEqual(COLORS["secondary_container"], "#e8def8")
        self.assertEqual(COLORS["on_secondary_container"], "#4a405b")
        self.assertEqual(COLORS["background"], "#f8f7fc")
        with self.assertRaises(ValueError):
            draw_icon(canvas, "missing", 0, 0)


if __name__ == "__main__":
    unittest.main()
