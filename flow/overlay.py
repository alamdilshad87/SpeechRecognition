"""Floating pill overlay (bottom-centre of screen) with live waveform and live words."""
import math
import time
import tkinter as tk

KEY = "#ff00fe"          # transparent colour key
BG = "#111114"
BORDER = "#2c2c33"
BAR = "#f5f5f7"
ACCENT = "#ff4d5e"

W, H = 640, 170          # window size; mostly transparent
CX, CY = W // 2, H - 30  # pill centre
TEXT_W = 560             # live words wrap width
TAIL_CHARS = 150         # roughly two lines

SIZES = {"idle": (44, 10), "listening": (168, 38), "processing": (110, 38), "message": (260, 38)}


class Overlay:
    def __init__(self, root: tk.Tk, levels):
        self.root = root
        self.levels = levels
        self.state = "idle"
        self.locked = False
        self.message = ""
        self._msg_until = 0.0
        self._w, self._h = SIZES["idle"]
        self.live_text = ""

        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-transparentcolor", KEY)
        root.attributes("-alpha", 0.96)
        root.configure(bg=KEY)
        self.canvas = tk.Canvas(root, width=W, height=H, bg=KEY, highlightthickness=0)
        self.canvas.pack()
        self._place()
        self._tick()

    # ---- public API (call from Tk thread) ----
    def set_state(self, state: str, locked: bool = False):
        self.state, self.locked = state, locked
        if state == "idle":
            self.live_text = ""

    def set_live_text(self, text: str):
        self.live_text = text

    def flash(self, text: str, seconds: float = 2.0):
        self.message, self._msg_until = text, time.time() + seconds

    # ---- internals ----
    def _place(self):
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = (sw - W) // 2
        y = sh - H - 40  # sit just above the taskbar
        self.root.geometry(f"{W}x{H}+{x}+{y}")

    def _pill(self, w, h, fill, outline, cx=CX, cy=CY):
        c = self.canvas
        x0, y0, x1, y1 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
        r = h / 2
        c.create_oval(x0, y0, x0 + h, y1, fill=outline, outline="")
        c.create_oval(x1 - h, y0, x1, y1, fill=outline, outline="")
        c.create_rectangle(x0 + r, y0, x1 - r, y1, fill=outline, outline="")
        i = 1.5
        c.create_oval(x0 + i, y0 + i, x0 + h - i, y1 - i, fill=fill, outline="")
        c.create_oval(x1 - h + i, y0 + i, x1 - i, y1 - i, fill=fill, outline="")
        c.create_rectangle(x0 + r, y0 + i, x1 - r, y1 - i, fill=fill, outline="")

    def _tick(self):
        state = "message" if time.time() < self._msg_until else self.state
        tw, th = SIZES[state]
        # Smooth spring towards target size.
        self._w += (tw - self._w) * 0.35
        self._h += (th - self._h) * 0.35
        c = self.canvas
        c.delete("all")
        self._pill(self._w, self._h, BG, BORDER)
        if self.live_text and state in ("listening", "processing"):
            self._draw_live_text()

        t = time.time()
        if state == "listening" and self._w > 120:
            self._draw_bars(t)
        elif state == "processing" and self._w > 80:
            for i in range(3):
                a = (math.sin(t * 6 - i * 0.8) + 1) / 2
                g = int(90 + 165 * a)
                col = f"#{g:02x}{g:02x}{g:02x}"
                x = CX + (i - 1) * 14
                c.create_oval(x - 3.5, CY - 3.5, x + 3.5, CY + 3.5, fill=col, outline="")
        elif state == "message" and self._w > 200:
            c.create_text(CX, CY, text=self.message, fill=BAR, font=("Segoe UI", 10))

        self.root.after(16, self._tick)

    def _draw_bars(self, t):
        c = self.canvas
        levels = list(self.levels)[-18:]
        n = len(levels)
        spacing = 5.5
        start = CX - (n - 1) * spacing / 2 + (6 if self.locked else 0)
        for i, lv in enumerate(levels):
            # Shape so centre bars are taller, plus a little idle shimmer.
            env = 1 - abs(i - (n - 1) / 2) / n
            shimmer = 0.08 * (1 + math.sin(t * 8 + i))
            h = 3 + 22 * max(lv * (0.5 + env), shimmer)
            x = start + i * spacing
            c.create_line(x, CY - h / 2, x, CY + h / 2, fill=BAR, width=2.6, capstyle="round")
        if self.locked:  # hands-free indicator
            x = CX - 168 / 2 + 18
            c.create_oval(x - 4, CY - 4, x + 4, CY + 4, fill=ACCENT, outline="")

    def _draw_live_text(self):
        """Last ~2 lines of what's been heard so far, in a box above the pill."""
        c, text = self.canvas, self.live_text.strip()
        if len(text) > TAIL_CHARS:
            cut = text.find(" ", len(text) - TAIL_CHARS)
            text = "…" + text[cut if cut != -1 else len(text) - TAIL_CHARS:]
        bottom = CY - 28          # gap above the pill
        pad_x, pad_y = 16, 10
        item = c.create_text(CX, bottom - pad_y, text=text, fill=BAR, font=("Segoe UI", 11),
                             width=TEXT_W, justify="center", anchor="s")
        x0, y0, x1, y1 = c.bbox(item)
        bw = min(W - 4, max(x1 - x0 + 2 * pad_x, 120))
        self._round_rect(CX - bw / 2, y0 - pad_y, CX + bw / 2, bottom, 12, BG, BORDER)
        c.tag_raise(item)

    def _round_rect(self, x0, y0, x1, y1, r, fill, outline):
        c = self.canvas
        for col, i in ((outline, 0), (fill, 1.5)):
            a0, b0, a1, b1 = x0 + i, y0 + i, x1 - i, y1 - i
            rr = r - i
            c.create_rectangle(a0 + rr, b0, a1 - rr, b1, fill=col, outline="")
            c.create_rectangle(a0, b0 + rr, a1, b1 - rr, fill=col, outline="")
            for cx_, cy_ in ((a0 + rr, b0 + rr), (a1 - rr, b0 + rr), (a0 + rr, b1 - rr), (a1 - rr, b1 - rr)):
                c.create_oval(cx_ - rr, cy_ - rr, cx_ + rr, cy_ + rr, fill=col, outline="")
