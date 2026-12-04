# -*- coding: utf-8 -*-
"""Steel from CAD - Step 2 of the CAD -> Revit steel workflow.

Places native Revit structural framing (beams) and structural columns from a
.steel.json file made by cad_steel_extract.py.

How to use:
  1. Open the structural plan of the level the steel goes on.
  2. Load the steel families whose types match the sections in the drawing
     (W12X26, IPE300, HSS8X8X1/2 ...).
  3. Click this button and pick the .steel.json file.

Every element it places gets "CAD-IMPORT <id> <section>" in Comments, so they
can be selected with a filter or schedule, and the whole run is one undo.

Runs in pyRevit (default IronPython engine) or RevitPythonShell.
"""
from __future__ import print_function

__title__ = "Steel\nfrom CAD"
__doc__ = "Place structural steel beams and columns from a CAD extract (.steel.json)."

import io
import json
import math
import os
import re

import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("System.Windows.Forms")

from Autodesk.Revit.DB import (  # noqa: E402
    BuiltInCategory, BuiltInParameter, ElementTransformUtils, FailureProcessingResult,
    FailureSeverity, FamilySymbol, FilteredElementCollector, IFailuresPreprocessor, Level,
    Line, Transaction, XYZ,
)
from Autodesk.Revit.DB.Structure import StructuralType  # noqa: E402
from Autodesk.Revit.UI import TaskDialog, TaskDialogCommonButtons, TaskDialogResult  # noqa: E402
from System.Windows.Forms import DialogResult, OpenFileDialog  # noqa: E402

try:
    text_type = unicode  # IronPython 2.7
except NameError:  # CPython 3
    text_type = str


# --------------------------------------------------------------------------
# SETTINGS - change these to suit the project
# --------------------------------------------------------------------------
SETTINGS = {
    # Where the CAD origin lands in Revit. With 0 / 0 / 0 the CAD origin goes
    # on Revit's internal origin, like "Import CAD > Origin to Origin".
    "offset_x_mm": 0.0,
    "offset_y_mm": 0.0,
    "rotation_deg": 0.0,
    # Columns go "up" from the plan's level to the next level above it,
    # or "down" from the level below up to the plan's level.
    "columns_go": "up",
    # Column height when there is no next level to reach.
    "column_height_mm": 3000.0,
    # When a section has no matching Revit type:
    #   "fallback" -> place it with the fallback type and flag it in Comments
    #   "skip"     -> do not place it (it is listed in the report)
    "missing_type": "fallback",
    # Type names to use as fallback (None = the first type loaded).
    "fallback_beam_type": None,
    "fallback_column_type": None,
    # CAD section -> Revit type name, for names that differ between the two,
    # e.g. {"TUBO100X100X3": "HSS100X100X3", "PHRC160X60X2": "C160X60X2"}
    "section_map": {},
    # Use the Z values from the drawing (relative to the level). Plans are
    # normally drawn flat, so this is off.
    "use_cad_z": False,
}

MM_PER_FT = 304.8
TAG = u"CAD-IMPORT"


def normalize_section(text):
    """Same rule as cad_steel_extract.py: 'W 12x26' -> 'W12X26', 'IPE-300' -> 'IPE300'."""
    s = text_type(text).upper().replace(u"×", u"X").replace(u",", u".")
    s = re.sub(r"\s+", u"", s)
    s = re.sub(r"^([A-Z]+)-(?=\d)", r"\1", s)
    return s


def type_name(symbol):
    p = symbol.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
    return p.AsString() if p else u""


class SwallowWarnings(IFailuresPreprocessor):
    """Keeps Revit from stopping on every 'beams overlap' style warning."""
    def PreprocessFailures(self, accessor):
        for f in accessor.GetFailureMessages():
            if f.GetSeverity() == FailureSeverity.Warning:
                accessor.DeleteWarning(f)
        return FailureProcessingResult.Continue


class TypeFinder(object):
    def __init__(self, doc, category, fallback_name):
        self.symbols = list(FilteredElementCollector(doc).OfCategory(category).OfClass(FamilySymbol))
        self.by_name = {}
        for s in self.symbols:
            self.by_name.setdefault(normalize_section(type_name(s)), []).append(s)
        self.section_map = dict((normalize_section(k), normalize_section(v))
                                for k, v in SETTINGS["section_map"].items())
        self.fallback = None
        if fallback_name:
            hits = self.by_name.get(normalize_section(fallback_name))
            self.fallback = hits[0] if hits else None
        if self.fallback is None and self.symbols:
            self.fallback = self.symbols[0]

    def find(self, section):
        """Returns (symbol, matched?)."""
        if section:
            key = normalize_section(section)
            key = self.section_map.get(key, key)
            hits = self.by_name.get(key)
            if hits:
                active = [h for h in hits if h.IsActive]
                return (active or hits)[0], True
        return self.fallback, False


def pick_file():
    dlg = OpenFileDialog()
    dlg.Title = "Pick the steel extract made by cad_steel_extract.py"
    dlg.Filter = "Steel extract (*.steel.json)|*.steel.json|JSON (*.json)|*.json"
    if dlg.ShowDialog() == DialogResult.OK:
        return dlg.FileName
    return None


def existing_imports(doc):
    count = 0
    for cat in (BuiltInCategory.OST_StructuralFraming, BuiltInCategory.OST_StructuralColumns):
        for e in FilteredElementCollector(doc).OfCategory(cat).WhereElementIsNotElementType():
            p = e.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
            if p and (p.AsString() or u"").startswith(TAG):
                count += 1
    return count


def main():
    doc = __revit__.ActiveUIDocument.Document  # noqa: F821 (provided by pyRevit / RevitPythonShell)

    level = getattr(doc.ActiveView, "GenLevel", None)
    if level is None:
        TaskDialog.Show("Steel from CAD", "Open the structural plan of the level the steel goes on, then run this again.")
        return

    path = pick_file()
    if not path:
        return
    with io.open(path, encoding="utf-8") as f:
        data = json.load(f)
    if data.get("units") != "mm" or "members" not in data:
        TaskDialog.Show("Steel from CAD", "This file was not made by cad_steel_extract.py.")
        return

    already = existing_imports(doc)
    if already:
        answer = TaskDialog.Show(
            "Steel from CAD",
            "This model already has {0} elements placed from CAD. Place this file as well?".format(already),
            TaskDialogCommonButtons.Yes | TaskDialogCommonButtons.No)
        if answer != TaskDialogResult.Yes:
            return

    levels = sorted(FilteredElementCollector(doc).OfClass(Level), key=lambda l: l.ProjectElevation)
    ids = [l.Id for l in levels]
    i = ids.index(level.Id)
    above = levels[i + 1] if i + 1 < len(levels) else None
    below = levels[i - 1] if i > 0 else None
    if SETTINGS["columns_go"] == "down":
        col_base, col_top = (below, level) if below else (level, None)
    else:
        col_base, col_top = level, above

    beams = TypeFinder(doc, BuiltInCategory.OST_StructuralFraming, SETTINGS["fallback_beam_type"])
    cols = TypeFinder(doc, BuiltInCategory.OST_StructuralColumns, SETTINGS["fallback_column_type"])

    rot = math.radians(SETTINGS["rotation_deg"])
    cr, sr = math.cos(rot), math.sin(rot)
    use_z = SETTINGS["use_cad_z"]

    def to_xyz(p, base_elev_ft):
        x = p[0] * cr - p[1] * sr + SETTINGS["offset_x_mm"]
        y = p[0] * sr + p[1] * cr + SETTINGS["offset_y_mm"]
        z = p[2] if use_z else 0.0
        return XYZ(x / MM_PER_FT, y / MM_PER_FT, base_elev_ft + z / MM_PER_FT)

    short = doc.Application.ShortCurveTolerance
    log = []           # (id, kind, cad section, revit type, result, element id)
    placed = {"beam": 0, "column": 0}
    flagged = {}
    missing_skipped = {}

    t = Transaction(doc, "Steel from CAD")
    t.Start()
    try:
        opts = t.GetFailureHandlingOptions()
        opts.SetFailuresPreprocessor(SwallowWarnings())
        t.SetFailureHandlingOptions(opts)

        for m in data["members"]:
            kind = m["kind"]
            finder = beams if kind == "beam" else cols
            section = m.get("section")
            sym, matched = finder.find(section)
            label = section or u"(no section)"

            if sym is None:
                log.append((m["id"], kind, label, u"", u"no {0} family loaded".format(kind), u""))
                continue
            if not matched and SETTINGS["missing_type"] == "skip":
                missing_skipped[label] = missing_skipped.get(label, 0) + 1
                log.append((m["id"], kind, label, u"", u"skipped: no matching type", u""))
                continue
            if not sym.IsActive:
                sym.Activate()
                doc.Regenerate()

            try:
                if kind == "beam":
                    p0 = to_xyz(m["start"], level.ProjectElevation)
                    p1 = to_xyz(m["end"], level.ProjectElevation)
                    if p0.DistanceTo(p1) < short:
                        log.append((m["id"], kind, label, u"", u"skipped: too short", u""))
                        continue
                    inst = doc.Create.NewFamilyInstance(Line.CreateBound(p0, p1), sym, level, StructuralType.Beam)
                else:
                    pt = to_xyz(m["point"], col_base.ProjectElevation)
                    inst = doc.Create.NewFamilyInstance(pt, sym, col_base, StructuralType.Column)
                    top_p = inst.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM)
                    off_p = inst.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_OFFSET_PARAM)
                    if col_top is not None:
                        top_p.Set(col_top.Id)
                        off_p.Set(0.0)
                    else:
                        top_p.Set(col_base.Id)
                        off_p.Set(SETTINGS["column_height_mm"] / MM_PER_FT)
                    angle = math.radians(m.get("rotation_deg") or 0.0) + rot
                    if abs(angle) > 1e-9:
                        axis = Line.CreateBound(pt, pt + XYZ.BasisZ)
                        ElementTransformUtils.RotateElement(doc, inst.Id, axis, angle)
            except Exception as ex:
                log.append((m["id"], kind, label, type_name(sym), u"failed: {0}".format(ex), u""))
                continue

            note = u"{0} {1} {2}".format(TAG, m["id"], label)
            if not matched:
                note += u" - TYPE NOT LOADED, placed as " + type_name(sym)
                flagged[label] = flagged.get(label, 0) + 1
            inst.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS).Set(note)
            placed[kind] += 1
            log.append((m["id"], kind, label, type_name(sym), u"placed" if matched else u"placed with fallback type",
                        inst.Id.ToString()))
        t.Commit()
    except Exception:
        t.RollBack()
        raise

    log_path = re.sub(r"\.json$", u"", path) + u".revit-log.csv"
    try:
        with io.open(log_path, "w", encoding="utf-8-sig") as f:
            f.write(u"id,kind,cad_section,revit_type,result,element_id\n")
            for row in log:
                f.write(u",".join(u'"{0}"'.format(text_type(v).replace(u'"', u"'")) for v in row) + u"\n")
    except Exception:
        log_path = None

    lines = [
        u"Placed {0} beams on {1}.".format(placed["beam"], level.Name),
        u"Placed {0} columns from {1} to {2}.".format(
            placed["column"], col_base.Name,
            col_top.Name if col_top is not None else u"+{0:.0f} mm".format(SETTINGS["column_height_mm"])),
    ]
    if flagged:
        lines.append(u"")
        lines.append(u"No Revit type for these sections; placed with a fallback type and flagged in Comments:")
        for k in sorted(flagged):
            lines.append(u"   {0} x {1}".format(flagged[k], k))
        lines.append(u"Load the right types, or add them to section_map in this script's SETTINGS.")
    if missing_skipped:
        lines.append(u"")
        lines.append(u"Skipped (no matching type):")
        for k in sorted(missing_skipped):
            lines.append(u"   {0} x {1}".format(missing_skipped[k], k))
    failed = [r for r in log if r[4].startswith(u"failed") or r[4].startswith(u"no ")]
    if failed:
        lines.append(u"")
        lines.append(u"{0} members could not be placed (see the log).".format(len(failed)))
    if log_path:
        lines.append(u"")
        lines.append(u"Log: " + log_path)
    report = u"\n".join(lines)
    print(report)
    TaskDialog.Show("Steel from CAD", report)


main()
