"""The floating pill at the bottom of the screen: waveform, live words and messages."""
import math
import time

from PIL import Image, ImageDraw, ImageFont

from flow.layered import LayeredWindow, active_screen

INK = (20, 19, 18)
PAPER = (250, 247, 242)
CORAL = (255, 107, 74)
GOLD = (240, 180, 80)

W, H = 660, 200          # drawing area at 100% scaling
PILL_Y = H - 34          # pill centre
GAP_BELOW = 8            # distance from the taskbar
TAIL_CHARS = 170         # live words: roughly the last two lines
SS = 2                   # shapes are drawn 2x larger, then shrunk, for smooth edges

SIZES = {"idle": (46, 9), "listening": (178, 42), "locked": (226, 42), "processing": (112, 42)}
FRAME_MS, IDLE_MS = 30, 120


def _font(name, px):
    for f in (name, "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(f, px)
        except OSError:
            continue
    return ImageFont.load_default()


def tail(text: str, limit: int = TAIL_CHARS) -> str:
    """The end of a long text, starting at a whole word."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text.find(" ", len(text) - limit)
    return "…" + text[cut if cut != -1 else len(text) - limit:]


def wrap(text: str, font, width: float) -> list:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and font.getlength(trial) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + ([line] if line else [])


class Painter:
    """Draws one frame as an RGBA image. Knows nothing about windows, so it can be tested."""

    def __init__(self, scale: float = 1.0):
        self.scale = scale
        self.size = (round(W * scale), round(H * scale))
        self.body = _font("segoeui.ttf", round(16 * scale))
        self.label = _font("seguisb.ttf", round(13.5 * scale))
        self._box = (None, None)     # (text, image) of the live words box

    def _shape(self, w, h, r, fill, line):
        """A smooth rounded rectangle with a hairline edge."""
        s = self.scale * SS
        im = Image.new("RGBA", (max(1, round(w * s)), max(1, round(h * s))), (*fill[:3], 0))
        ImageDraw.Draw(im).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=r * s,
                                             fill=fill, outline=line, width=max(1, round(s)))
        return im

    def _paste(self, base, im, cx, cy):
        """Shrink a drawn shape and place it centred at (cx, cy) in 100% units."""
        im = im.resize((max(1, im.width // SS), max(1, im.height // SS)), Image.BILINEAR)
        base.alpha_composite(im, (max(0, round(cx * self.scale - im.width / 2)),
                                  max(0, round(cy * self.scale - im.height / 2))))

    def message_width(self, text: str) -> float:
        return min(W - 20, self.label.getlength(text) / self.scale + 52)

    def frame(self, state, w, h, t=0.0, levels=(), locked=False, seconds=0.0, message="",
              text="") -> Image.Image:
        base = Image.new("RGBA", self.size, (0, 0, 0, 0))
        if text and state in ("listening", "processing"):
            self._live_words(base, text)
        idle = state == "idle"
        pill = self._shape(w, h, h / 2, (*INK, 150 if idle else 240), (255, 255, 255, 70 if idle else 38))
        d, s = ImageDraw.Draw(pill), self.scale * SS
        mid = pill.height / 2
        if state == "listening" and w > 130:
            self._bars(d, s, pill.width / 2 - (4 * s if locked else 0), mid, t, levels, locked)
            if locked:  # hands-free: a steady dot, so you know it's still listening
                x, r = 20 * s, 4.5 * s
                d.ellipse((x - r, mid - r, x + r, mid + r), fill=CORAL)
        elif state == "processing" and w > 70:
            for i in range(3):
                a = (math.sin(t * 6 - i * 0.8) + 1) / 2
                x, r = pill.width / 2 + (i - 1) * 15 * s, (2.8 + 1.4 * a) * s
                d.ellipse((x - r, mid - r, x + r, mid + r), fill=(*PAPER, int(110 + 145 * a)))
        elif state == "message":
            x, r = 20 * s, 3.5 * s
            d.ellipse((x - r, mid - r, x + r, mid + r), fill=GOLD)
        self._paste(base, pill, W / 2, PILL_Y)
        if state == "message" and w > self.message_width(message) - 14:
            ImageDraw.Draw(base).text((self.size[0] / 2 + 8 * self.scale, PILL_Y * self.scale), message,
                                      font=self.label, fill=PAPER, anchor="mm")
        if state == "listening" and locked and w > 200 and seconds >= 1:
            ImageDraw.Draw(base).text(((W / 2 + w / 2 - 18) * self.scale, PILL_Y * self.scale),
                                      f"{int(seconds) // 60}:{int(seconds) % 60:02d}", font=self.label,
                                      fill=(*PAPER, 200), anchor="rm")
        return base

    def _bars(self, d, s, cx, mid, t, levels, locked):
        n = 15 if locked else 19
        levels = ([0.0] * n + list(levels))[-n:]
        gap = 6.4 * s
        for i, lv in enumerate(levels):
            env = 1 - (abs(i - (n - 1) / 2) / n) * 1.3         # taller in the middle
            shimmer = 0.10 * (1 + math.sin(t * 7 + i * 0.9))   # alive even in silence
            half = (2.2 + 12.5 * max(lv * (0.35 + 0.75 * env), shimmer * env)) * s
            x, r = cx + (i - (n - 1) / 2) * gap, 1.6 * s
            heat = min(1.0, lv * 1.1)
            col = tuple(round(p + (c - p) * heat * 0.85) for p, c in zip(PAPER, CORAL))
            d.rounded_rectangle((x - r, mid - half, x + r, mid + half), radius=r, fill=col)

    def _live_words(self, base, text):
        text = tail(text)
        if self._box[0] != text:
            lines = wrap(text, self.body, 560 * self.scale)[-3:]
            line_h = 24
            bw = max(self.body.getlength(l) for l in lines) / self.scale + 40
            im = self._shape(bw, len(lines) * line_h + 22, 14, (*INK, 236), (255, 255, 255, 34))
            im = im.resize((im.width // SS, im.height // SS), Image.BILINEAR)
            d = ImageDraw.Draw(im)
            for i, line in enumerate(lines):
                d.text((im.width / 2, (11 + line_h * (i + .5)) * self.scale), line, font=self.body,
                       fill=PAPER if i == len(lines) - 1 else (*PAPER, 175), anchor="mm")
            self._box = (text, im)
        im = self._box[1]
        base.alpha_composite(im, (round((self.size[0] - im.width) / 2),
                                  max(0, round((PILL_Y - 32) * self.scale) - im.height)))


class Overlay:
    def __init__(self, root, levels):
        self.root, self.levels = root, levels
        self.state, self.locked = "idle", False
        self.message, self._msg_until = "", 0.0
        self.live_text = ""
        self.show_idle = True
        self._since = 0.0
        self._w, self._h = SIZES["idle"]
        self._drawn = None
        self.window = LayeredWindow()
        self._place()
        self._tick()

    # ---- public API (call from the Tk thread) ----
    def set_state(self, state: str, locked: bool = False):
        if state == "listening" and self.state != "listening":
            self._since = time.time()
            self._place()        # follow the user to the screen they are working on
        self.state, self.locked = state, locked
        if state == "idle":
            self.live_text = ""

    def set_live_text(self, text: str):
        self.live_text = text

    def flash(self, text: str, seconds: float = 2.0):
        self.message, self._msg_until = text, time.time() + seconds

    def close(self):
        self.window.close()

    # ---- internals ----
    def _place(self):
        (left, _top, right, bottom), scale = active_screen()
        if getattr(self, "painter", None) is None or self.painter.scale != scale:
            self.painter = Painter(scale)
        w, h = self.painter.size
        self.x, self.y = (left + right - w) // 2, bottom - h + round((H - PILL_Y - 21 - GAP_BELOW) * scale)
        self._drawn = None

    def _tick(self):
        now = time.time()
        state = "message" if now < self._msg_until and self.state != "listening" else self.state
        tw, th = (self.painter.message_width(self.message), 42) if state == "message" else (
            SIZES["locked" if state == "listening" and self.locked else state])
        self._w += (tw - self._w) * 0.45
        self._h += (th - self._h) * 0.45
        if abs(tw - self._w) < 0.5 and abs(th - self._h) < 0.5:
            self._w, self._h = tw, th
        settled = (self._w, self._h) == (tw, th)
        still = settled and state in ("idle", "message")
        if state == "idle" and settled and not self.show_idle:
            self.window.hide()
            self._drawn = None
        else:
            key = (state, self.message) if still else None
            if key is None or key != self._drawn:   # nothing moved: nothing to draw
                self.window.show(self.painter.frame(
                    state, self._w, self._h, now, list(self.levels), self.locked,
                    now - self._since, self.message, self.live_text), self.x, self.y)
                if self._drawn is None and still:
                    self.window.raise_()
                self._drawn = key
        self.root.after(IDLE_MS if still else FRAME_MS, self._tick)
