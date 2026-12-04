#!/usr/bin/env python3
"""
cad_steel_extract.py - Step 1 of the CAD -> Revit steel workflow.

Reads a steel framing plan (DXF, or DWG when the free ODA File Converter is
installed). It finds the beams and columns on the steel layers, reads each
member's section from the text, leaders, block attributes or layer names
around it, and writes:

    <name>.steel.json   -> read by revit/place_steel.py inside Revit
    <name>.steel.csv    -> the same members as a table, for checking in Excel

Usage:
    python cad_steel_extract.py plan.dxf
    python cad_steel_extract.py plan.dwg --units m --config my_office.json

Requires: pip install ezdxf
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import json
import math
import re
import statistics
import sys
from pathlib import Path

try:
    import ezdxf
    from ezdxf.math import Vec3
except ImportError:  # pragma: no cover
    sys.exit("This script needs the ezdxf library. Install it with:  pip install ezdxf")


# --------------------------------------------------------------------------
# Default settings. Override any of them with --config my_settings.json
# (see config.example.json). Distances are in millimetres.
# --------------------------------------------------------------------------
DEFAULT_CONFIG = {
    # Layers (wildcards, case-insensitive) whose lines/polylines are beams.
    "beam_layers": ["*VIGA*", "*BEAM*", "*FRAMING*", "*CORREA*", "*PURLIN*",
                    "*JOIST*", "*VIGUETA*", "*GIRDER*", "*S-STEEL*", "*ACERO*"],
    # Layers whose blocks, circles or small closed outlines are columns.
    "column_layers": ["*COLUMN*", "*COLUMNA*", "*COL-*", "*-COL*", "*PILAR*"],
    # Layers to ignore even if they match the patterns above.
    "ignore_layers": ["*GRID*", "*EJE*", "*DIM*", "*COTA*", "*HATCH*", "*TEXT*"],
    # Text is searched for section names on every layer unless this is set.
    "text_layers": ["*"],
    # How far (mm) from a member a section label may be and still belong to it.
    "label_search_radius": 1500,
    # A text label whose angle differs from the beam's by more than this
    # counts as a worse match (a penalty of label_search_radius).
    "label_angle_tolerance_deg": 15,
    # Members shorter than this (mm) are ignored (ticks, hatching, symbols).
    "min_beam_length": 300,
    # Closed outlines on column layers bigger than this (mm) are not columns.
    "max_column_size": 1500,
    # Split a beam where it runs through a column (Revit beams should end at
    # their supports).
    "split_beams_at_columns": True,
    # Section used when nothing labels a member (null -> left blank, Revit
    # step uses its fallback type and flags the element).
    "default_beam_section": None,
    "default_column_section": None,
    # Rename sections after reading them, e.g. {"TUBO100X100X3": "HSS100X100X3"}.
    "section_aliases": {},
    # Regular expressions (case-insensitive) that recognise a section name
    # inside a text. Add the office's own designations here.
    "section_patterns": [
        r"\bW\s*\d{1,3}(?:\.\d+)?\s*[xX×]\s*\d{1,4}(?:\.\d+)?\b",          # W12X26, W310X38.7
        r"\bHSS\s*\d[\d./]*\s*[xX×]\s*\.?\d[\d./]*(?:\s*[xX×]\s*\.?\d[\d./]*)?",  # HSS6X6X1/4, HSS6.625X.280
        r"\b(?:IPE|IPN|HEA|HEB|HEM|UPN|UPE|UB|UC|PFC)\s*-?\s*\d{2,4}(?:\s*[xX×]\s*\d+(?:\.\d+)?)?\b",  # IPE300, HEB 200, UB 305x165x40
        r"\b(?:MC|WT|C|S|HP)\s*\d{1,3}\s*[xX×]\s*\d{1,3}(?:\.\d+)?\b",     # C10X15.3, HP12X53
        r"\bL\s*\d[\d./]*\s*[xX×]\s*\d[\d./]*\s*[xX×]\s*\.?\d[\d./]*",   # L4X4X1/4, L50X50X5
        r"\b(?:PHR|PER|PERLIN|PTE|PTS|PTR|TUBO|TUB|CAJON)\s*[A-Z]?\s*\d[\d.,]*(?:\s*[xX×]\s*\d[\d.,]*){1,3}",  # PHR C 160X60X2, TUBO 100X100X3
    ],
}

INSUNITS_TO_MM = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 14: 100.0}
UNIT_NAMES_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}


# --------------------------------------------------------------------------
# Section names
# --------------------------------------------------------------------------
def normalize_section(text):
    """'W 12x26' -> 'W12X26', 'IPE-300' -> 'IPE300', 'PHR C 160x60x2' -> 'PHRC160X60X2'.

    revit/place_steel.py uses the same rule on Revit type names, so the two
    meet in the middle whatever spacing or case either side uses.
    """
    s = text.upper().replace("×", "X").replace(",", ".")
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"^([A-Z]+)-(?=\d)", r"\1", s)
    return s


def find_section(text, patterns):
    for pat in patterns:
        m = pat.search(text)
        if m:
            return m.group(0).strip()
    return None


def apply_alias(section, aliases):
    if section is None:
        return None
    norm = normalize_section(section)
    return normalize_section(aliases.get(norm, norm))


# --------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------
def layer_matches(layer, patterns):
    up = layer.upper()
    return any(fnmatch.fnmatchcase(up, p.upper()) for p in patterns)


def point_segment_distance(p, a, b):
    """Distance from p to segment ab (XY only) and the parameter t along it."""
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.hypot(p[0] - ax, p[1] - ay), 0.0
    t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2
    tc = max(0.0, min(1.0, t))
    return math.hypot(p[0] - (ax + tc * dx), p[1] - (ay + tc * dy)), t


def angle_diff_deg(a, b):
    """Smallest difference between two line directions (0-90 deg)."""
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def seg_angle_deg(a, b):
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


# --------------------------------------------------------------------------
# Reading the drawing
# --------------------------------------------------------------------------
class Raw:
    def __init__(self):
        self.segments = []   # (start Vec3, end Vec3, layer, section_from_layer)
        self.columns = []    # dict(point, rotation, layer, section, source)
        self.labels = []     # dict(point, angle, section_raw, kind, layer)
        self.skipped_arcs = 0


def entity_text(e):
    t = e.dxftype()
    if t == "TEXT" or t == "ATTRIB":
        return e.dxf.text
    if t == "MTEXT":
        return e.plain_text()
    if t == "MULTILEADER" and e.has_mtext_content:
        return e.get_mtext_content()
    return None


def collect(entities, raw, cfg, patterns, parent_layer=None, depth=0):
    for e in entities:
        t = e.dxftype()
        layer = e.dxf.get("layer", "0")
        if layer == "0" and parent_layer:
            layer = parent_layer  # entities on layer 0 inside a block take the block's layer
        ignored = layer_matches(layer, cfg["ignore_layers"])
        is_beam_layer = not ignored and layer_matches(layer, cfg["beam_layers"])
        is_col_layer = not ignored and layer_matches(layer, cfg["column_layers"])
        layer_section = find_section(layer.replace("_", " ").replace("-", " "), patterns)

        # ---- labels -------------------------------------------------------
        if t in ("TEXT", "MTEXT", "MULTILEADER") and layer_matches(layer, cfg["text_layers"]):
            text = entity_text(e) or ""
            sec = find_section(text, patterns)
            if sec:
                if t == "MULTILEADER":
                    pt, kind = None, "leader"
                    for ldr in e.context.leaders:
                        for line in ldr.lines:
                            if line.vertices:
                                pt = Vec3(line.vertices[0])
                                break
                        if pt is not None:
                            break
                    if pt is None:
                        continue
                    angle = None
                else:
                    kind = "text"
                    pt = Vec3(e.dxf.insert)
                    angle = e.dxf.get("rotation", 0.0) if t == "TEXT" else e.get_rotation()
                raw.labels.append(dict(point=pt, angle=angle, section_raw=sec, kind=kind, layer=layer))
            continue

        if t == "LEADER":
            continue

        # ---- columns ------------------------------------------------------
        if is_col_layer and t == "INSERT":
            sec, src = None, None
            for att in e.attribs:
                sec = find_section(att.dxf.text, patterns)
                if sec:
                    src = "block attribute"
                    break
            if not sec:
                sec = find_section(e.dxf.name.replace("_", " "), patterns)
                src = "block name" if sec else None
            if not sec and layer_section:
                sec, src = layer_section, "layer name"
            raw.columns.append(dict(point=Vec3(e.dxf.insert), rotation=e.dxf.get("rotation", 0.0),
                                    layer=layer, section=sec, source=src))
            continue
        if is_col_layer and t in ("CIRCLE", "LWPOLYLINE", "POLYLINE"):
            if t == "CIRCLE":
                center, size, rot = Vec3(e.dxf.center), 2 * e.dxf.radius, 0.0
            else:
                if not e.is_closed:
                    continue
                pts = [Vec3(p) for p in (e.vertices_in_wcs() if t == "LWPOLYLINE" else e.points())]
                if len(pts) < 3:
                    continue
                xs, ys = [p.x for p in pts], [p.y for p in pts]
                center = Vec3((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, pts[0].z)
                size = max(max(xs) - min(xs), max(ys) - min(ys))
                # orientation of the outline's first edge, folded into 0-90 deg
                rot = seg_angle_deg(pts[0], pts[1]) % 90.0
            if size * cfg["_mm"] > cfg["max_column_size"]:
                continue
            raw.columns.append(dict(point=center, rotation=rot, layer=layer,
                                    section=layer_section, source="layer name" if layer_section else None))
            continue

        # ---- blocks: look inside (beams drawn as blocks, nested xrefs) ----
        if t == "INSERT":
            # tag blocks: an attribute holding a section name is a label
            for att in e.attribs:
                sec = find_section(att.dxf.text, patterns)
                if sec:
                    raw.labels.append(dict(point=Vec3(att.dxf.insert), angle=att.dxf.get("rotation", 0.0),
                                           section_raw=sec, kind="text", layer=layer))
            if depth < 4:
                try:
                    collect(e.virtual_entities(), raw, cfg, patterns, parent_layer=layer, depth=depth + 1)
                except Exception:
                    pass
            continue

        # ---- beams --------------------------------------------------------
        if not is_beam_layer:
            continue
        if t == "LINE":
            raw.segments.append((Vec3(e.dxf.start), Vec3(e.dxf.end), layer, layer_section))
        elif t == "LWPOLYLINE":
            pts = list(e.vertices_in_wcs())
            bulges = [v[4] for v in e.get_points("xyseb")]
            n = len(pts)
            count = n if e.closed else n - 1
            for i in range(count):
                if abs(bulges[i]) > 1e-9:
                    raw.skipped_arcs += 1
                    continue
                raw.segments.append((Vec3(pts[i]), Vec3(pts[(i + 1) % n]), layer, layer_section))
        elif t == "POLYLINE":
            pts = [Vec3(p) for p in e.points()]
            n = len(pts)
            count = n if e.is_closed else n - 1
            for i in range(count):
                raw.segments.append((pts[i], pts[(i + 1) % n], layer, layer_section))
        elif t in ("ARC", "SPLINE", "ELLIPSE"):
            raw.skipped_arcs += 1


# --------------------------------------------------------------------------
# Turning raw geometry into members
# --------------------------------------------------------------------------
def dedupe_segments(segments, tol):
    seen, out = set(), []
    for s in segments:
        a, b = s[0], s[1]
        ka = (round(a.x / tol), round(a.y / tol), round(b.x / tol), round(b.y / tol))
        kb = (ka[2], ka[3], ka[0], ka[1])
        if ka in seen or kb in seen:
            continue
        seen.add(ka)
        out.append(s)
    return out


def dedupe_points(cols, tol):
    out = []
    for c in cols:
        dup = next((o for o in out if (o["point"] - c["point"]).magnitude < tol), None)
        if dup is None:
            out.append(c)
        elif not dup["section"] and c["section"]:
            dup.update(section=c["section"], source=c["source"])
    return out


def split_at_columns(segments, columns, tol):
    out = []
    for a, b, layer, lsec in segments:
        cuts = []
        for c in columns:
            d, t = point_segment_distance(c["point"], a, b)
            if d < tol and 1e-3 < t < 1 - 1e-3:
                cuts.append(t)
        pts = [a] + [a + (b - a) * t for t in sorted(cuts)] + [b]
        for i in range(len(pts) - 1):
            out.append((pts[i], pts[i + 1], layer, lsec))
    return out


def best_label_for_segment(a, b, labels, radius, angle_tol):
    seg_ang = seg_angle_deg(a, b)
    best, best_score = None, None
    for lab in labels:
        d, t = point_segment_distance(lab["point"], a, b)
        if d > radius or t < -0.05 or t > 1.05:
            continue
        score = d
        if lab["kind"] == "leader":
            score -= radius  # a leader arrow touching the beam is the strongest evidence
        elif lab["angle"] is not None and angle_diff_deg(lab["angle"], seg_ang) > angle_tol:
            score += radius
        if best_score is None or score < best_score:
            best, best_score = (lab, d), score
    return best


def best_label_for_point(p, labels, radius):
    best = None
    for lab in labels:
        d = (lab["point"] - p).vec2.magnitude
        if d <= radius and (best is None or d < best[1]):
            best = (lab, d)
    return best


def detect_scale(doc, raw, units_arg):
    if units_arg:
        return UNIT_NAMES_TO_MM[units_arg], units_arg, "given with --units"
    code = doc.header.get("$INSUNITS", 0)
    if code in INSUNITS_TO_MM:
        name = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m", 14: "dm"}[code]
        return INSUNITS_TO_MM[code], name, "from the drawing's INSUNITS setting"
    lengths = [(s[1] - s[0]).magnitude for s in raw.segments if (s[1] - s[0]).magnitude > 0]
    if not lengths:
        return 1.0, "mm", "GUESSED (drawing has no units and no beams) - use --units"
    med = statistics.median(lengths)
    if med < 100:
        return 1000.0, "m", "GUESSED from typical beam length %.3g - check, or use --units" % med
    return 1.0, "mm", "GUESSED from typical beam length %.3g - check, or use --units" % med


def load_doc(path):
    if path.suffix.lower() == ".dwg":
        from ezdxf.addons import odafc
        if not odafc.is_installed():
            sys.exit("Reading .dwg needs the free ODA File Converter "
                     "(https://www.opendesign.com/guestfiles/oda_file_converter).\n"
                     "Or open the drawing in AutoCAD and use Save As > DXF, then run this on the .dxf.")
        return odafc.readfile(str(path))
    try:
        return ezdxf.readfile(str(path))
    except ezdxf.DXFStructureError:
        from ezdxf import recover
        doc, auditor = recover.readfile(str(path))
        return doc


def extract(path, cfg, units_arg=None):
    doc = load_doc(path)
    patterns = [re.compile(p, re.IGNORECASE) for p in cfg["section_patterns"]]
    aliases = {normalize_section(k): v for k, v in cfg["section_aliases"].items()}

    # First pass with a provisional scale just to get the geometry, then fix the scale.
    cfg["_mm"] = 1.0
    raw = Raw()
    collect(doc.modelspace(), raw, cfg, patterns)
    mm, unit_name, unit_note = detect_scale(doc, raw, units_arg)
    if mm != 1.0:
        cfg["_mm"] = mm
        raw = Raw()
        collect(doc.modelspace(), raw, cfg, patterns)

    to_du = 1.0 / mm  # mm -> drawing units
    radius = cfg["label_search_radius"] * to_du
    tol = 5.0 * to_du

    columns = dedupe_points(raw.columns, tol * 10)
    segments = dedupe_segments(raw.segments, tol)
    if cfg["split_beams_at_columns"]:
        segments = split_at_columns(segments, columns, max(tol * 10, 50 * to_du))
    segments = [s for s in segments if (s[1] - s[0]).magnitude * mm >= cfg["min_beam_length"]]

    members = []
    for i, (a, b, layer, lsec) in enumerate(segments, 1):
        sec, src, dist = None, None, None
        if lsec:
            sec, src = lsec, "layer name"
        else:
            hit = best_label_for_segment(a, b, raw.labels, radius, cfg["label_angle_tolerance_deg"])
            if hit:
                sec, src, dist = hit[0]["section_raw"], hit[0]["kind"], hit[1] * mm
            elif cfg["default_beam_section"]:
                sec, src = cfg["default_beam_section"], "default"
        members.append(dict(
            id="B%d" % i, kind="beam", layer=layer,
            section=apply_alias(sec, aliases), section_raw=sec, section_source=src,
            label_distance_mm=None if dist is None else round(dist, 1),
            start=[round(a.x * mm, 2), round(a.y * mm, 2), round(a.z * mm, 2)],
            end=[round(b.x * mm, 2), round(b.y * mm, 2), round(b.z * mm, 2)],
            length_mm=round((b - a).magnitude * mm, 1),
        ))

    for i, c in enumerate(columns, 1):
        sec, src, dist = c["section"], c["source"], None
        if not sec:
            hit = best_label_for_point(c["point"], raw.labels, radius)
            if hit:
                sec, src, dist = hit[0]["section_raw"], hit[0]["kind"], hit[1] * mm
            elif cfg["default_column_section"]:
                sec, src = cfg["default_column_section"], "default"
        p = c["point"]
        members.append(dict(
            id="C%d" % i, kind="column", layer=c["layer"],
            section=apply_alias(sec, aliases), section_raw=sec, section_source=src,
            label_distance_mm=None if dist is None else round(dist, 1),
            point=[round(p.x * mm, 2), round(p.y * mm, 2), round(p.z * mm, 2)],
            rotation_deg=round(c["rotation"], 3),
        ))

    beams = [m for m in members if m["kind"] == "beam"]
    cols = [m for m in members if m["kind"] == "column"]
    sections = {}
    for m in members:
        key = "%s %s" % (m["kind"], m["section"] or "(no section)")
        sections[key] = sections.get(key, 0) + 1
    summary = dict(
        beams=len(beams), columns=len(cols),
        beams_without_section=sum(1 for m in beams if not m["section"]),
        columns_without_section=sum(1 for m in cols if not m["section"]),
        curved_segments_skipped=raw.skipped_arcs,
        section_labels_found=len(raw.labels),
        count_by_section=dict(sorted(sections.items())),
    )
    return dict(
        source=path.name, units="mm",
        drawing_units=unit_name, drawing_units_note=unit_note,
        summary=summary, members=members,
    )


def write_csv(result, path):
    cols = ["id", "kind", "section", "section_raw", "section_source", "label_distance_mm", "layer",
            "x1_mm", "y1_mm", "z1_mm", "x2_mm", "y2_mm", "z2_mm", "length_mm", "rotation_deg"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for m in result["members"]:
            p1 = m.get("start") or m.get("point")
            p2 = m.get("end") or ["", "", ""]
            w.writerow([m["id"], m["kind"], m["section"] or "", m["section_raw"] or "",
                        m["section_source"] or "", m["label_distance_mm"] if m["label_distance_mm"] is not None else "",
                        m["layer"], *p1, *p2, m.get("length_mm", ""), m.get("rotation_deg", "")])


def list_layers(path):
    doc = load_doc(path)
    counts = {}
    for e in doc.modelspace():
        key = e.dxf.get("layer", "0")
        counts.setdefault(key, {})
        counts[key][e.dxftype()] = counts[key].get(e.dxftype(), 0) + 1
    for layer in sorted(counts):
        kinds = ", ".join("%s %d" % kv for kv in sorted(counts[layer].items()))
        print("%-40s %s" % (layer, kinds))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Extract steel beams and columns from a CAD plan for Revit.")
    ap.add_argument("drawing", type=Path, help=".dxf (or .dwg with ODA File Converter installed)")
    ap.add_argument("-o", "--out", type=Path, help="output .json (default: <drawing>.steel.json)")
    ap.add_argument("--config", type=Path, help="JSON file overriding the default settings")
    ap.add_argument("--units", choices=sorted(UNIT_NAMES_TO_MM), help="drawing units, when the file doesn't say")
    ap.add_argument("--list-layers", action="store_true", help="only list layers and what is on them")
    args = ap.parse_args(argv)

    if not args.drawing.exists():
        sys.exit("File not found: %s" % args.drawing)
    if args.list_layers:
        list_layers(args.drawing)
        return 0

    cfg = dict(DEFAULT_CONFIG)
    if args.config:
        user = json.loads(args.config.read_text(encoding="utf-8"))
        unknown = set(user) - set(DEFAULT_CONFIG)
        if unknown:
            sys.exit("Unknown setting(s) in %s: %s" % (args.config, ", ".join(sorted(unknown))))
        cfg.update(user)

    result = extract(args.drawing, cfg, args.units)
    out = args.out or args.drawing.with_suffix(".steel.json")
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    write_csv(result, out.with_suffix(".csv"))

    s = result["summary"]
    print("Drawing units: %s (%s)" % (result["drawing_units"], result["drawing_units_note"]))
    print("Beams:   %d  (%d without a section)" % (s["beams"], s["beams_without_section"]))
    print("Columns: %d  (%d without a section)" % (s["columns"], s["columns_without_section"]))
    if s["curved_segments_skipped"]:
        print("Curved segments skipped: %d" % s["curved_segments_skipped"])
    for k, v in s["count_by_section"].items():
        print("   %4d  %s" % (v, k))
    if s["beams"] == 0 and s["columns"] == 0:
        print("\nNothing found on the steel layers. Run with --list-layers to see the layer names,\n"
              "then put them in a --config file (see config.example.json).")
    print("Wrote %s and %s" % (out, out.with_suffix(".csv")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
