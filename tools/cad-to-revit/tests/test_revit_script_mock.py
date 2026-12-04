"""Runs the pyRevit script against a small fake of the Revit API.

This does not replace a test in Revit; it checks the script's own logic
(type matching, units, levels, column tops, comments, the report) end to end
on the extract made by test_extract.py.
"""
import json
import math
import runpy
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "revit" / "DDES.extension" / "DDES.tab" / "Steel.panel" / "Steel from CAD.pushbutton" / "script.py"
sys.path.insert(0, str(HERE))


# ---------------------------------------------------------------- fake API --
class Enum:
    def __init__(self, *names):
        for n in names:
            setattr(self, n, n)


BuiltInCategory = Enum("OST_StructuralFraming", "OST_StructuralColumns")
BuiltInParameter = Enum("SYMBOL_NAME_PARAM", "ALL_MODEL_INSTANCE_COMMENTS",
                        "FAMILY_TOP_LEVEL_PARAM", "FAMILY_TOP_LEVEL_OFFSET_PARAM")
StructuralType = Enum("Beam", "Column")
FailureSeverity = Enum("Warning", "Error")
FailureProcessingResult = Enum("Continue")


class _Flags(int):
    pass


class TaskDialogCommonButtons:
    Yes, No = _Flags(1), _Flags(2)


TaskDialogResult = Enum("Yes", "No")
DialogResult = Enum("OK", "Cancel")


class XYZ:
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z

    def __add__(self, o):
        return XYZ(self.X + o.X, self.Y + o.Y, self.Z + o.Z)

    def DistanceTo(self, o):
        return math.sqrt((self.X - o.X) ** 2 + (self.Y - o.Y) ** 2 + (self.Z - o.Z) ** 2)


XYZ.BasisZ = XYZ(0, 0, 1)


class Line:
    def __init__(self, a, b):
        self.a, self.b = a, b

    @staticmethod
    def CreateBound(a, b):
        if a.DistanceTo(b) < 1e-6:
            raise ValueError("curve too short")
        return Line(a, b)


class Id:
    _n = 1000

    def __init__(self):
        Id._n += 1
        self.v = Id._n

    def ToString(self):
        return str(self.v)

    def __eq__(self, o):
        return isinstance(o, Id) and o.v == self.v

    def __hash__(self):
        return self.v


class Param:
    def __init__(self, v=None):
        self.v = v

    def Set(self, v):
        self.v = v

    def AsString(self):
        return self.v


class Element:
    def __init__(self, category):
        self.Id = Id()
        self.category = category
        self.params = {}

    def get_Parameter(self, bip):
        return self.params.setdefault(bip, Param())


class FamilySymbol(Element):
    def __init__(self, category, name):
        Element.__init__(self, category)
        self.params[BuiltInParameter.SYMBOL_NAME_PARAM] = Param(name)
        self.IsActive = False

    def Activate(self):
        self.IsActive = True


class Level(Element):
    def __init__(self, name, elev_ft):
        Element.__init__(self, None)
        self.Name, self.ProjectElevation = name, elev_ft


class Instance(Element):
    def __init__(self, category, symbol, geom, level, stype):
        Element.__init__(self, category)
        self.symbol, self.geom, self.level, self.stype = symbol, geom, level, stype
        self.rotation = 0.0


class ElementTransformUtils:
    @staticmethod
    def RotateElement(doc, eid, axis, angle):
        doc.by_id[eid].rotation += angle


class IFailuresPreprocessor:
    pass


class FilteredElementCollector:
    def __init__(self, doc):
        self.items = list(doc.elements)

    def OfCategory(self, cat):
        self.items = [e for e in self.items if e.category == cat]
        return self

    def OfClass(self, cls):
        self.items = [e for e in self.items if isinstance(e, cls)]
        return self

    def WhereElementIsNotElementType(self):
        self.items = [e for e in self.items if isinstance(e, Instance)]
        return self

    def __iter__(self):
        return iter(self.items)


class Transaction:
    def __init__(self, doc, name):
        self.doc = doc

    def Start(self):
        self.doc.tx = "open"

    def Commit(self):
        self.doc.tx = "committed"

    def RollBack(self):
        self.doc.tx = "rolled back"

    def GetFailureHandlingOptions(self):
        return types.SimpleNamespace(SetFailuresPreprocessor=lambda p: None)

    def SetFailureHandlingOptions(self, o):
        pass


class Creator:
    def __init__(self, doc):
        self.doc = doc

    def NewFamilyInstance(self, geom, symbol, level, stype):
        assert self.doc.tx == "open", "element created outside a transaction"
        assert symbol.IsActive, "symbol used before Activate()"
        cat = (BuiltInCategory.OST_StructuralFraming if stype == StructuralType.Beam
               else BuiltInCategory.OST_StructuralColumns)
        inst = Instance(cat, symbol, geom, level, stype)
        self.doc.add(inst)
        return inst


class Doc:
    def __init__(self):
        self.elements, self.by_id, self.tx = [], {}, None
        self.Create = Creator(self)
        self.Application = types.SimpleNamespace(ShortCurveTolerance=0.00256)

    def add(self, e):
        self.elements.append(e)
        self.by_id[e.Id] = e
        return e

    def Regenerate(self):
        pass


class TaskDialog:
    shown = []

    @staticmethod
    def Show(title, msg, buttons=None):
        TaskDialog.shown.append(msg)
        return TaskDialogResult.Yes


class OpenFileDialog:
    next_file = None

    def ShowDialog(self):
        self.FileName = OpenFileDialog.next_file
        return DialogResult.OK


def install_fakes():
    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m

    mod("clr", AddReference=lambda name: None)
    mod("Autodesk")
    mod("Autodesk.Revit")
    mod("Autodesk.Revit.DB", BuiltInCategory=BuiltInCategory, BuiltInParameter=BuiltInParameter,
        ElementTransformUtils=ElementTransformUtils, FailureProcessingResult=FailureProcessingResult,
        FailureSeverity=FailureSeverity, FamilySymbol=FamilySymbol,
        FilteredElementCollector=FilteredElementCollector, IFailuresPreprocessor=IFailuresPreprocessor,
        Level=Level, Line=Line, Transaction=Transaction, XYZ=XYZ)
    mod("Autodesk.Revit.DB.Structure", StructuralType=StructuralType)
    mod("Autodesk.Revit.UI", TaskDialog=TaskDialog, TaskDialogCommonButtons=TaskDialogCommonButtons,
        TaskDialogResult=TaskDialogResult)
    mod("System")
    mod("System.Windows")
    mod("System.Windows.Forms", DialogResult=DialogResult, OpenFileDialog=OpenFileDialog)


# ------------------------------------------------------------------ test ---
def build_model():
    doc = Doc()
    l1 = doc.add(Level("Level 1", 0.0))
    l2 = doc.add(Level("Level 2", 4000 / 304.8))
    doc.add(Level("Level 3", 8000 / 304.8))
    F, C = BuiltInCategory.OST_StructuralFraming, BuiltInCategory.OST_StructuralColumns
    doc.add(FamilySymbol(F, "W14X30"))
    doc.add(FamilySymbol(F, "W12X26"))
    doc.add(FamilySymbol(F, "W8X10"))
    doc.add(FamilySymbol(C, "HSS8X8X1/2"))
    doc.ActiveView = types.SimpleNamespace(GenLevel=l2)
    return doc, l1, l2


def test_place():
    import test_extract
    test_extract.test_extract()
    extract = HERE / "_out" / "plan.steel.json"
    data = json.loads(extract.read_text(encoding="utf-8"))

    install_fakes()
    doc, l1, l2 = build_model()
    OpenFileDialog.next_file = str(extract)
    TaskDialog.shown = []
    uidoc = types.SimpleNamespace(Document=doc)
    runpy.run_path(str(SCRIPT), init_globals={"__revit__": types.SimpleNamespace(ActiveUIDocument=uidoc)},
                   run_name="__main__")

    assert doc.tx == "committed"
    beams = [e for e in doc.elements if isinstance(e, Instance) and e.stype == StructuralType.Beam]
    cols = [e for e in doc.elements if isinstance(e, Instance) and e.stype == StructuralType.Column]
    assert len(beams) == 18 and len(cols) == 12

    def name(sym):
        return sym.params[BuiltInParameter.SYMBOL_NAME_PARAM].v

    # Types matched by name; IPE300 and the unlabeled beam fall back and are flagged
    counts = {}
    for b in beams:
        counts[name(b.symbol)] = counts.get(name(b.symbol), 0) + 1
    # no fallback_beam_type set -> the first type loaded (W14X30) stands in
    assert counts == {"W14X30": 11, "W12X26": 7}, counts
    flagged = [b for b in beams if "TYPE NOT LOADED" in b.params[BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS].v]
    assert len(flagged) == 2

    # Units: CAD mm -> Revit feet, beam on Level 2's elevation
    b = next(b for b in beams if name(b.symbol) == "W14X30")
    assert abs(b.geom.a.DistanceTo(b.geom.b) * 304.8 - 6000) < 1e-6
    assert abs(b.geom.a.Z - l2.ProjectElevation) < 1e-9 and b.level is l2

    # Columns: Level 2 -> Level 3
    c = cols[0]
    assert c.level is l2
    top = c.params[BuiltInParameter.FAMILY_TOP_LEVEL_PARAM].v
    assert doc.by_id[top].Name == "Level 3"
    assert c.params[BuiltInParameter.FAMILY_TOP_LEVEL_OFFSET_PARAM].v == 0.0
    xs = sorted({round(c.geom.X * 304.8) for c in cols})
    assert xs == [0, 6000, 12000, 18000]

    assert "Placed 18 beams on Level 2." in TaskDialog.shown[-1]
    assert (HERE / "_out" / "plan.steel.revit-log.csv").exists()

    # Running it again warns about the elements already placed
    runpy.run_path(str(SCRIPT), init_globals={"__revit__": types.SimpleNamespace(ActiveUIDocument=uidoc)},
                   run_name="__main__")
    assert any("already has 30 elements placed from CAD" in m for m in TaskDialog.shown)
    assert len(data["members"]) == 30


if __name__ == "__main__":
    test_place()
    print("revit script mock test passed")
