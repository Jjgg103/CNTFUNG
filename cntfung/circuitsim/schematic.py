"""Dibujo del esquema del circuito en un ``tk.Canvas``.

El árbol se dibuja de forma recursiva: cada nodo calcula primero su tamaño
(:meth:`SchematicRenderer.size`) y después se dibuja en una posición dada,
con la línea de conexión a la altura de su centro:

* **Serie**: hijos uno detrás de otro en horizontal.
* **Paralelo**: hijos apilados en vertical entre dos barras verticales.
"""
from __future__ import annotations

import tkinter as tk

from .elements import CPE, Capacitor, CircuitNode, Element, Inductor, Parallel, Resistor, Series
from .units import eng

EL_W, EL_H = 78, 54          # caja de un elemento (incluye etiquetas)
BODY = 30                     # ancho del símbolo dentro de la caja
GAP = 10                      # cable entre elementos en serie
PAD = 14                      # cable entre barra del paralelo y la rama
VGAP = 6                      # separación vertical entre ramas en paralelo
LEAD = 22                     # cables de los terminales


class SchematicRenderer:
    """Dibuja un :class:`CircuitNode` en un canvas de Tkinter."""

    def __init__(self, canvas: tk.Canvas, wire: str = "#222", accent: str = "#1f6fb4",
                 text: str = "#222", muted: str = "#666"):
        self.cv = canvas
        self.wire, self.accent, self.text, self.muted = wire, accent, text, muted

    # -- tamaños ------------------------------------------------------------
    def size(self, node: CircuitNode) -> tuple[float, float]:
        if isinstance(node, Element):
            return EL_W, EL_H
        sizes = [self.size(c) for c in node.children]
        if isinstance(node, Series):
            return sum(w for w, _ in sizes) + GAP * (len(sizes) - 1), max(h for _, h in sizes)
        return max(w for w, _ in sizes) + 2 * PAD, sum(h for _, h in sizes) + VGAP * (len(sizes) - 1)

    # -- dibujo ---------------------------------------------------------------
    def render(self, root: CircuitNode) -> None:
        """Borra el canvas y dibuja el circuito centrado y escalado."""
        cv = self.cv
        cv.delete("all")
        cv.update_idletasks()
        W = max(cv.winfo_width(), 200)
        H = max(cv.winfo_height(), 120)
        w, h = self.size(root)
        total_w = w + 2 * LEAD
        x0 = LEAD
        yc = h / 2 + 4
        self._line(0, yc, x0, yc)
        self._line(x0 + w, yc, x0 + w + LEAD, yc)
        for x in (0, total_w):
            cv.create_oval(x - 4, yc - 4, x + 4, yc + 4, outline=self.wire, fill="white", width=2)
        self._draw(root, x0, yc)
        # escalar para que quepa
        s = min(1.0, (W - 16) / total_w, (H - 16) / (h + 8))
        cv.scale("all", 0, 0, s, s)
        bx0, by0, bx1, by1 = cv.bbox("all")
        cv.move("all", (W - (bx1 - bx0)) / 2 - bx0, (H - (by1 - by0)) / 2 - by0)

    def _draw(self, node: CircuitNode, x: float, yc: float) -> None:
        w, h = self.size(node)
        if isinstance(node, Element):
            self._element(node, x, yc)
        elif isinstance(node, Series):
            cx = x
            for i, c in enumerate(node.children):
                cw, _ = self.size(c)
                self._draw(c, cx, yc)
                cx += cw
                if i < len(node.children) - 1:
                    self._line(cx, yc, cx + GAP, yc)
                    cx += GAP
        elif isinstance(node, Parallel):
            top = yc - h / 2
            ys = []
            for c in node.children:
                cw, ch = self.size(c)
                cy = top + ch / 2
                inner = w - 2 * PAD
                bx = x + PAD + (inner - cw) / 2
                self._line(x, cy, bx, cy)
                self._line(bx + cw, cy, x + w, cy)
                self._draw(c, bx, cy)
                ys.append(cy)
                top += ch + VGAP
            y_lo, y_hi = min(ys + [yc]), max(ys + [yc])
            self._line(x, y_lo, x, y_hi)
            self._line(x + w, y_lo, x + w, y_hi)
            for xx in (x, x + w):
                self.cv.create_oval(xx - 2.5, yc - 2.5, xx + 2.5, yc + 2.5, fill=self.wire, outline="")

    def _line(self, x0, y0, x1, y1, color=None, width=2):
        self.cv.create_line(x0, y0, x1, y1, fill=color or self.wire, width=width, capstyle="round")

    def _element(self, el: Element, x: float, yc: float) -> None:
        cx = x + EL_W / 2
        b0, b1 = cx - BODY / 2, cx + BODY / 2
        self._line(x, yc, b0, yc)
        self._line(b1, yc, x + EL_W, yc)
        a = self.accent
        if isinstance(el, Resistor):
            pts = [b0, yc]
            n = 6
            for i in range(n):
                pts += [b0 + (i + 0.5) * BODY / n, yc + (-7 if i % 2 == 0 else 7)]
            pts += [b1, yc]
            self.cv.create_line(*pts, fill=a, width=2, joinstyle="miter")
        elif isinstance(el, Capacitor):
            self._line(b0, yc, cx - 4, yc)
            self._line(cx + 4, yc, b1, yc)
            self._line(cx - 4, yc - 12, cx - 4, yc + 12, a, 3)
            self._line(cx + 4, yc - 12, cx + 4, yc + 12, a, 3)
        elif isinstance(el, Inductor):
            r = BODY / 8
            for i in range(4):
                x0 = b0 + i * 2 * r
                self.cv.create_arc(x0, yc - r, x0 + 2 * r, yc + r, start=0, extent=180,
                                   style="arc", outline=a, width=2)
        elif isinstance(el, CPE):
            self._line(b0, yc, cx - 6, yc)
            self._line(cx + 6, yc, b1, yc)
            for dx in (-6, 6):
                self.cv.create_line(cx + dx - 5, yc - 12, cx + dx, yc, cx + dx - 5, yc + 12,
                                    fill=a, width=3)
        else:
            self.cv.create_rectangle(b0, yc - 9, b1, yc + 9, outline=a, width=2)
            self.cv.create_text(cx, yc, text=el.prefix, fill=a, font=("TkDefaultFont", 8, "bold"))
        self.cv.create_text(cx, yc - 19, text=el.name, fill=self.text, font=("TkDefaultFont", 9, "bold"))
        self.cv.create_text(cx, yc + 21, text=self._value_text(el), fill=self.muted,
                            font=("TkDefaultFont", 8))

    @staticmethod
    def _value_text(el: Element) -> str:
        ps = el.parameters()
        if isinstance(el, CPE):
            return f"{eng(ps[0].value, '', 3, si=True)} n={ps[1].value:.2f}"
        return eng(ps[0].value, ps[0].unit, 3)
