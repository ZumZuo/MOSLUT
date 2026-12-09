"""
Draw the schematics that the page shows under each form, as SVG files in
moslut/static/schematics: the NFET and the PFET with their four terminals
labelled, and each circuit block for either type of input device (and
each load of the common-source stage, and the source follower with its
bulk tied to the rail or to its source).

The drawings are made with schemdraw and matplotlib, which only this
script needs, so the package takes neither, and the SVG files are kept
in the repository. To draw them again:

    pip install schemdraw matplotlib
    python tools/draw_schematics.py

Each circuit is written once, for an NFET input device, with ground at
the bottom, and the PFET version is the same circuit turned upside down
with every device of the other type, which is how the blocks of
moslut.blocks treat the two.
"""

import re
from pathlib import Path

import matplotlib
import matplotlib.pyplot
import schemdraw
import schemdraw.elements as elm
from schemdraw.segments import Segment

matplotlib.rcParams["mathtext.fontset"] = "cm"
matplotlib.rcParams["svg.fonttype"] = "path"
# The same drawing gives the same file, so a file only changes in git
# when its drawing does.
matplotlib.rcParams["svg.hashsalt"] = "moslut"
schemdraw.use("matplotlib")

OUT = Path(__file__).resolve().parent.parent / "moslut" / "static" / "schematics"

# The size of the symbols and the labels, and the line width.
FONT = 22
WIDTH = 1.8


def tex(text):
    """
    A label in LaTeX, with its subscripts upright as the page sets them,
    as $V_{out}$ becomes $V_{\\mathrm{out}}$.
    """

    return re.sub(r"_\{([^{}\\]+)\}", r"_{\\mathrm{\1}}", text)


class Mos(elm.Element):
    """
    A MOSFET with its four terminals: the gate plate with its lead, the
    channel apart from it, the drain and the source off its two ends,
    the arrow on the source (out of an NFET, into a PFET) and the bulk
    off its middle. The source is at the bottom of an NFET and at the
    top of a PFET, and `facing` = -1 puts the gate on the right, as for
    the second device of a pair.
    """

    H, GAP, W, LEAD, GATE, BULK = 0.55, 0.22, 0.6, 0.55, 0.7, 0.45

    def __init__(self, kind="n", facing=1, **kwargs):
        super().__init__(**kwargs)

        h, gap, w, lead, gate, bulk = (
            self.H, self.GAP, self.W, self.LEAD, self.GATE, self.BULK
        )
        source = -1 if kind == "n" else 1
        drain = -source

        def x(points):
            return [(facing * px, py) for px, py in points]

        self.segments.append(Segment(x([(0, -h), (0, h)])))
        self.segments.append(Segment(x([(-gate, 0), (0, 0)])))
        self.segments.append(Segment(x([(gap, -h - 0.08), (gap, h + 0.08)])))
        self.segments.append(Segment(x([
            (gap, drain * h * 0.8), (gap + w, drain * h * 0.8),
            (gap + w, drain * (h + lead)),
        ])))
        self.segments.append(Segment(x([
            (gap + w, source * h * 0.8), (gap + w, source * (h + lead)),
        ])))
        arrow = [(gap, source * h * 0.8), (gap + w, source * h * 0.8)]
        self.segments.append(Segment(
            x(arrow if kind == "n" else arrow[::-1]),
            arrow="->", arrowwidth=0.18, arrowlength=0.24,
        ))
        self.segments.append(Segment(x([(gap, 0), (gap + w + bulk, 0)])))

        self.anchors["gate"] = (facing * -gate, 0)
        self.anchors["drain"] = (facing * (gap + w), drain * (h + lead))
        self.anchors["source"] = (facing * (gap + w), source * (h + lead))
        self.anchors["bulk"] = (facing * (gap + w + bulk), 0)
        self.anchors["center"] = (0, 0)


class Circuit:
    """
    One drawing, written for an NFET input device with ground at the
    bottom, which `polarity` "p" turns upside down with every device of
    the other type and the rails swapped.
    """

    def __init__(self, polarity):
        self.flip = polarity == "p"
        self.d = schemdraw.Drawing(show=False)
        self.d.config(fontsize=FONT, lw=WIDTH)

    def at(self, x, y):
        return (x, -y if self.flip else y)

    def kind(self, same):
        main = "p" if self.flip else "n"
        return main if same else {"n": "p", "p": "n"}[main]

    def mos(self, x, y, name, same=True, facing=1, bulk="rail"):
        """
        A device centred at (x, y), named `name`, of the input's type
        (`same`) or the other, with its bulk at its own rail, or tied to
        its source with bulk="source".
        """

        kind = self.kind(same)
        cx, cy = self.at(x, y)
        # Upright, whatever direction the last line was drawn in.
        m = self.d.add(Mos(kind, facing=facing).at((cx, cy)).theta(0))
        # The name sits beyond the bulk and its rail symbol, clear of
        # the wires of the drain and the source.
        self.d.add(elm.Label().at((cx + facing * 2.1, cy)).label(
            tex(name), loc="right" if facing == 1 else "left", fontsize=FONT - 1,
        ))
        if bulk == "rail":
            self.rail_at(m.absanchors["bulk"], kind)
        elif bulk == "source":
            bx, by = m.absanchors["bulk"]
            sx, sy = m.absanchors["source"]
            self.wire((bx, by), (bx, sy), (sx, sy))
            self.dot((sx, sy))
        return m

    def rail_at(self, point, kind):
        """
        The rail a device's bulk is tied to, on a short lead, ground under
        an NFET and the supply over a PFET.
        """

        x, y = point
        end = (x, y - 0.35) if kind == "n" else (x, y + 0.35)
        self.d.add(elm.Line().at(point).to(end))
        if kind == "n":
            self.d.add(elm.Ground(lead=False).at(end).theta(0))
        else:
            self.d.add(elm.Vdd(lead=False).at(end).theta(0))

    def wire(self, *points):
        for start, end in zip(points, points[1:]):
            self.d.add(elm.Line().at(start).to(end))

    def dot(self, point, open_=False):
        self.d.add(elm.Dot(open=open_, radius=0.07).at(point))

    def ground(self, point):
        """The rail of the input device at `point`, ground for an NFET."""

        if self.flip:
            self.d.add(elm.Vdd().at(point).theta(0).label(tex("$V_{DD}$")))
        else:
            self.d.add(elm.Ground().at(point).theta(0))

    def supply(self, point):
        """The other rail at `point`, the supply for an NFET input."""

        if self.flip:
            self.d.add(elm.Ground().at(point).theta(0))
        else:
            self.d.add(elm.Vdd().at(point).theta(0).label(tex("$V_{DD}$")))

    def current(self, top, bottom, name, side="right"):
        """
        An ideal current source between `top` and `bottom`, whose arrow
        points down the page in either version, as the current flows from
        the supply at the top towards ground at the bottom.
        """

        (x, y1), (_, y2) = self.at(*top), self.at(*bottom)
        # Drawn upwards, which schemdraw places reliably, with its arrow
        # turned round to point down.
        self.d.add(elm.SourceI().at((x, min(y1, y2))).to((x, max(y1, y2))).reverse().label(
            tex(name), loc="top" if side == "right" else "bot",
        ))

    def load(self, node, name="$C_{L}$"):
        """
        The load capacitance from `node` down to ground, which stays at
        ground in the PFET version as well, as a load is drawn.
        """

        x, y = self.at(*node)
        self.dot((x, y))
        self.d.add(elm.Capacitor().at((x, y)).to((x, y - 1.2)).label(
            tex(name), loc="bot",
        ))
        self.d.add(elm.Ground().at((x, y - 1.2)).theta(0))

    def resistor(self, top, bottom, name):
        self.d.add(elm.Resistor().at(self.at(*top)).to(self.at(*bottom)).label(
            tex(name), loc="bot",
        ))

    def side(self, loc):
        """A label's side, with top and bottom swapped upside down."""

        if self.flip:
            return {"top": "bottom", "bottom": "top"}.get(loc, loc)
        return loc

    def terminal(self, point, name, loc):
        """An open terminal, such as an input or the output, named."""

        loc = self.side(loc)

        self.d.add(elm.Dot(open=True, radius=0.08).at(point).label(
            tex(name), loc=loc,
        ))

    def node(self, point, name, loc):
        """A node inside the circuit that the result names, such as V_tail."""

        self.dot(point)
        self.d.add(elm.Label().at(point).label(
            tex(name), loc=self.side(loc), fontsize=FONT - 2,
        ))

    def save(self, name):
        OUT.mkdir(parents=True, exist_ok=True)
        path = OUT / f"{name}.svg"
        # schemdraw sizes a label by the length of its LaTeX, which
        # leaves wide margins, so matplotlib's own measure of the text
        # trims them.
        figure = self.d.draw(show=False).fig
        figure.savefig(str(path), transparent=True, bbox_inches="tight", pad_inches=0.04)
        matplotlib.pyplot.close("all")
        # Without the metadata, which holds the time it was drawn.
        text = re.sub(r"\s*<metadata>.*?</metadata>", "", path.read_text(), flags=re.S)
        path.write_text(text)


def device(polarity):
    c = Circuit(polarity)
    m = c.d.add(Mos(polarity))
    a = m.absanchors
    c.d.add(elm.Line().at(a["gate"]).left(0.4))
    c.d.add(elm.Label().at((a["gate"][0] - 0.4, 0)).label("$G$", loc="left", fontsize=FONT + 12))
    top, bottom = ("$D$", "$S$") if polarity == "n" else ("$S$", "$D$")
    up = a["drain"] if polarity == "n" else a["source"]
    down = a["source"] if polarity == "n" else a["drain"]
    c.d.add(elm.Line().at(up).up(0.4))
    c.d.add(elm.Label().at((up[0], up[1] + 0.4)).label(top, loc="top", fontsize=FONT + 12))
    c.d.add(elm.Line().at(down).down(0.4))
    c.d.add(elm.Label().at((down[0], down[1] - 0.4)).label(bottom, loc="bottom", fontsize=FONT + 12))
    c.d.add(elm.Line().at(a["bulk"]).right(0.4))
    c.d.add(elm.Label().at((a["bulk"][0] + 0.4, 0)).label("$B$", loc="right", fontsize=FONT + 12))
    c.save(f"device_{'nfet' if polarity == 'n' else 'pfet'}")


def current_mirror(polarity):
    c = Circuit(polarity)
    P = c.at
    c.mos(0, 0, "$M_{1}$", facing=-1)
    c.mos(2.6, 0, "$M_{2}$")
    c.wire(P(0.7, 0), P(1.9, 0))
    c.wire(P(-0.82, 1.1), P(-0.82, 1.6), P(1.3, 1.6), P(1.3, 0))
    c.dot(P(1.3, 0))
    c.dot(P(-0.82, 1.6))
    c.current((-0.82, 3.6), (-0.82, 1.6), "$I_{in}$", side="left")
    c.supply(P(-0.82, 3.6))
    c.wire(P(3.42, 1.1), P(3.42, 2.0))
    c.terminal(P(3.42, 2.0), "$I_{out}$", "top")
    c.wire(P(-0.82, -1.1), P(-0.82, -1.7), P(3.42, -1.7), P(3.42, -1.1))
    c.ground(P(1.3, -1.7))
    c.save(f"current_mirror_{polarity}fet")


def diode_load(polarity):
    c = Circuit(polarity)
    P = c.at
    c.mos(0, 0, "$M$")
    c.wire(P(0.82, 1.1), P(0.82, 1.6), P(-1.1, 1.6), P(-1.1, 0), P(-0.7, 0))
    c.dot(P(0.82, 1.6))
    c.current((0.82, 3.6), (0.82, 1.6), "$I_{D}$")
    c.supply(P(0.82, 3.6))
    c.wire(P(0.82, 1.6), P(2.0, 1.6))
    c.terminal(P(2.0, 1.6), "$V_{out}$", "right")
    c.ground(P(0.82, -1.1))
    c.save(f"diode_load_{polarity}fet")


def common_source(polarity, load):
    c = Circuit(polarity)
    P = c.at
    c.mos(0, 0, "$M_{1}$")
    c.wire(P(-0.7, 0), P(-1.3, 0))
    c.terminal(P(-1.3, 0), "$V_{in}$", "left")
    c.ground(P(0.82, -1.1))
    c.wire(P(0.82, 1.1), P(0.82, 1.8), P(4.2, 1.8))
    c.dot(P(0.82, 1.8))
    c.terminal(P(4.2, 1.8), "$V_{out}$", "right")
    c.load((3.5, 1.8))

    if load == "resistive":
        c.resistor((0.82, 4.0), (0.82, 1.8), "$R$")
        c.supply(P(0.82, 4.0))
    else:
        c.mos(0, 2.9, "$M_{load}$", same=False)
        c.supply(P(0.82, 4.0))
        if load == "current_source":
            c.wire(P(-0.7, 2.9), P(-1.3, 2.9))
            c.terminal(P(-1.3, 2.9), "$V_{bias}$", "left")
        else:
            c.wire(P(0.82, 1.8), P(-1.1, 1.8), P(-1.1, 2.9), P(-0.7, 2.9))

    c.save(f"common_source_{load}_{polarity}fet")


def source_follower(polarity, bulk):
    c = Circuit(polarity)
    P = c.at
    c.mos(0, 0, "$M_{1}$", bulk=bulk)
    c.wire(P(0.82, 1.1), P(0.82, 1.5))
    c.supply(P(0.82, 1.5))
    c.wire(P(-0.7, 0), P(-1.3, 0))
    c.terminal(P(-1.3, 0), "$V_{in}$", "left")
    c.wire(P(0.82, -1.1), P(0.82, -1.6), P(4.4, -1.6))
    c.dot(P(0.82, -1.6))
    c.terminal(P(4.4, -1.6), "$V_{out}$", "right")
    c.current((0.82, -1.6), (0.82, -3.6), "$I_{D}$", side="left")
    c.ground(P(0.82, -3.6))
    c.load((3.7, -1.6))
    c.save(f"source_follower_{'tied' if bulk == 'source' else 'rail'}_{polarity}fet")


def _pair(c, right, names, tail=True):
    """
    The input pair with its drains at x = 0.82 and `right`, and below it
    the tail: an ideal current source or the tail device M5.
    """

    P = c.at
    c.mos(0, 0, names[0])
    c.mos(right + 0.82, 0, names[1], facing=-1)
    c.wire(P(-0.7, 0), P(-1.3, 0))
    c.terminal(P(-1.3, 0), "$V_{in+}$", "left")
    c.wire(P(right + 1.52, 0), P(right + 2.1, 0))
    c.terminal(P(right + 2.1, 0), "$V_{in-}$", "right")
    mid = (0.82 + right) / 2
    c.wire(P(0.82, -1.1), P(0.82, -1.6), P(right, -1.6), P(right, -1.1))
    c.node(P(mid, -1.6), "$V_{tail}$", "top")
    if tail:
        c.mos(mid - 0.82, -2.7, "$M_{5}$")
        c.wire(P(mid - 1.52, -2.7), P(mid - 2.1, -2.7))
        c.terminal(P(mid - 2.1, -2.7), "$V_{bias,tail}$", "left")
        c.ground(P(mid, -3.8))
    return mid


def differential_pair(polarity):
    c = Circuit(polarity)
    P = c.at
    right = 5.4
    mid = _pair(c, right, ("$M_{1}$", "$M_{2}$"), tail=False)
    c.current((mid, -1.6), (mid, -3.6), "$I_{tail}$")
    c.ground(P(mid, -3.6))
    for x, name in ((0.82, "$V_{D1}$"), (right, "$V_{D2}$")):
        c.wire(P(x, 1.1), P(x, 1.8))
        c.terminal(P(x, 1.8), name, "top")
    c.save(f"differential_pair_{polarity}fet")


def cascode_stage(polarity):
    c = Circuit(polarity)
    P = c.at
    c.mos(0, 0, "$M_{1}$")
    c.wire(P(-0.7, 0), P(-1.3, 0))
    c.terminal(P(-1.3, 0), "$V_{in}$", "left")
    c.ground(P(0.82, -1.1))
    c.mos(0, 2.8, "$M_{2}$")
    c.wire(P(0.82, 1.1), P(0.82, 1.7))
    c.node(P(0.82, 1.4), "$X$", "left")
    c.wire(P(-0.7, 2.8), P(-1.3, 2.8))
    c.terminal(P(-1.3, 2.8), "$V_{bias,cas}$", "left")
    c.wire(P(0.82, 3.9), P(0.82, 4.4), P(2.4, 4.4))
    c.dot(P(0.82, 4.4))
    c.terminal(P(2.4, 4.4), "$V_{out}$", "right")
    c.current((0.82, 6.4), (0.82, 4.4), "$I_{D}$")
    c.supply(P(0.82, 6.4))
    c.save(f"cascode_stage_{polarity}fet")


def ota_5t(polarity):
    c = Circuit(polarity)
    P = c.at
    right = 5.6
    mid = _pair(c, right, ("$M_{1}$", "$M_{2}$"))
    # The mirror load, with M3 diode-connected on the side of M1.
    c.mos(1.64, 3.6, "$M_{3}$", same=False, facing=-1)
    c.mos(right - 0.82, 3.6, "$M_{4}$", same=False)
    c.wire(P(2.34, 3.6), P(right - 1.52, 3.6))
    c.wire(P(0.82, 1.1), P(0.82, 2.5))
    c.wire(P(right, 1.1), P(right, 2.5))
    c.wire(P(0.82, 1.8), P(mid, 1.8), P(mid, 3.6))
    c.dot(P(0.82, 1.8))
    c.dot(P(mid, 3.6))
    c.wire(P(0.82, 4.7), P(0.82, 5.1), P(right, 5.1), P(right, 4.7))
    c.supply(P(mid, 5.1))
    c.wire(P(right, 1.8), P(right + 4.6, 1.8))
    c.dot(P(right, 1.8))
    c.terminal(P(right + 4.6, 1.8), "$V_{out}$", "right")
    c.load((right + 3.9, 1.8))
    c.save(f"ota_5t_{polarity}fet")


def telescopic_ota(polarity):
    c = Circuit(polarity)
    P = c.at
    right = 6.4
    _pair(c, right, ("$M_{1}$", "$M_{1}'$"))
    rows = (
        (2.8, "$M_{2}$", "$M_{2}'$", True, "$V_{bias,cas}$"),
        (5.6, "$M_{3}$", "$M_{3}'$", False, "$V_{bias,3}$"),
        (8.4, "$M_{4}$", "$M_{4}'$", False, "$V_{bias,4}$"),
    )
    below = 1.1
    for y, left_name, right_name, same, bias in rows:
        c.mos(0, y, left_name, same=same)
        c.mos(right + 0.82, y, right_name, same=same, facing=-1)
        for x in (0.82, right):
            c.wire(P(x, below), P(x, y - 1.1))
        c.wire(P(-0.7, y), P(-1.3, y))
        c.terminal(P(-1.3, y), bias, "left")
        c.wire(P(right + 1.52, y), P(right + 2.1, y))
        c.terminal(P(right + 2.1, y), bias, "right")
        below = y + 1.1
    c.wire(P(0.82, below), P(0.82, below + 0.4), P(right, below + 0.4), P(right, below))
    c.supply(P(2.62, below + 0.4))
    out = 4.2
    c.dot(P(right, out))
    c.wire(P(right, out), P(right + 5.6, out))
    c.terminal(P(right + 5.6, out), "$V_{out}$", "right")
    c.load((right + 4.9, out))
    c.save(f"telescopic_ota_{polarity}fet")


def main():
    for polarity in "np":
        device(polarity)
        current_mirror(polarity)
        diode_load(polarity)
        for load in ("current_source", "resistive", "diode"):
            common_source(polarity, load)
        for bulk in ("rail", "source"):
            source_follower(polarity, bulk)
        differential_pair(polarity)
        cascode_stage(polarity)
        ota_5t(polarity)
        telescopic_ota(polarity)


if __name__ == "__main__":
    main()
