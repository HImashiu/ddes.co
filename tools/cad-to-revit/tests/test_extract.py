"""Builds a small steel framing plan as DXF and checks what the extractor reads.

Run:  python -m pytest tests   (or just: python tests/test_extract.py)
"""
import json
import sys
from pathlib import Path

import ezdxf
from ezdxf.math import Vec2

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cad_steel_extract as cse  # noqa: E402


def make_plan(path, insunits=6):
    """3 x 2 bays, 6 m x 8 m, drawn in metres."""
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = insunits
    msp = doc.modelspace()
    for name in ("S-VIGAS", "S-COLUMNAS", "EJES", "S-TEXTO"):
        doc.layers.add(name)

    blk = doc.blocks.new("COL")
    blk.add_lwpolyline([(-0.1, -0.1), (0.1, -0.1), (0.1, 0.1), (-0.1, 0.1)], close=True)
    blk.add_attdef("SECCION", (0.15, 0.15), dxfattribs={"height": 0.1})

    xs, ys = [0, 6, 12, 18], [0, 8, 16]
    for x in xs:
        for y in ys:
            ins = msp.add_blockref("COL", (x, y), dxfattribs={"layer": "S-COLUMNAS"})
            ins.add_attrib("SECCION", "HSS8X8X1/2", (x + 0.15, y + 0.15))

    # Grid lines: must be ignored
    for x in xs:
        msp.add_line((x, -2), (x, 18), dxfattribs={"layer": "EJES"})

    # Girders along X: one continuous polyline per row, to be split at columns
    for y in ys:
        msp.add_lwpolyline([(0, y), (18, y)], dxfattribs={"layer": "S-VIGAS"})
        for x in (3, 9, 15):
            msp.add_text("W14X30", dxfattribs={"layer": "S-TEXTO", "height": 0.15}).set_placement((x, y + 0.2))

    # Beams along Y with rotated tags
    for x in xs:
        for y0 in (0, 8):
            msp.add_line((x, y0), (x, y0 + 8), dxfattribs={"layer": "S-VIGAS"})
            if not (x == 18 and y0 == 8):  # leave one beam unlabeled on purpose
                msp.add_text("W12x26", dxfattribs={"layer": "S-TEXTO", "height": 0.15, "rotation": 90}
                             ).set_placement((x - 0.2, y0 + 4))
    # A duplicate drawn on top
    msp.add_line((0, 8), (0, 0), dxfattribs={"layer": "S-VIGAS"})

    # Filler beam labelled with a multileader pointing at it
    msp.add_line((3, 0), (3, 8), dxfattribs={"layer": "S-VIGAS"})
    ml = msp.add_multileader_mtext("Standard", dxfattribs={"layer": "S-TEXTO"})
    ml.set_content("IPE 300")
    ml.add_leader_line(ezdxf.render.mleader.ConnectionSide.left, [Vec2(3, 5)])
    ml.build(Vec2(4.5, 6.5))

    # Little tick mark on the beam layer: must be dropped as too short
    msp.add_line((9, 8), (9.05, 8.05), dxfattribs={"layer": "S-VIGAS"})

    doc.saveas(path)


def test_extract(tmp_path=None):
    tmp = Path(tmp_path) if tmp_path else HERE / "_out"
    tmp.mkdir(exist_ok=True)
    dxf = tmp / "plan.dxf"
    make_plan(dxf)
    assert cse.main([str(dxf)]) == 0
    result = json.loads((tmp / "plan.steel.json").read_text(encoding="utf-8"))

    beams = [m for m in result["members"] if m["kind"] == "beam"]
    cols = [m for m in result["members"] if m["kind"] == "column"]
    by_sec = {}
    for b in beams:
        by_sec.setdefault(b["section"], []).append(b)

    assert result["drawing_units"] == "m"
    assert len(cols) == 12 and all(c["section"] == "HSS8X8X1/2" for c in cols)
    # 3 rows x 3 spans after splitting at columns
    assert len(by_sec["W14X30"]) == 9
    assert all(abs(b["length_mm"] - 6000) < 1 for b in by_sec["W14X30"])
    # 8 Y-beams, one unlabeled, duplicate removed
    assert len(by_sec["W12X26"]) == 7
    assert len(by_sec[None]) == 1 and by_sec[None][0]["start"][0] == 18000
    # Leader-labelled filler
    assert len(by_sec["IPE300"]) == 1 and by_sec["IPE300"][0]["section_source"] == "leader"
    assert len(beams) == 9 + 8 + 1
    # Coordinates in mm
    c = next(c for c in cols if c["point"][:2] == [18000.0, 16000.0])
    assert c
    assert (tmp / "plan.steel.csv").exists()


def test_units_guess_and_override():
    tmp = HERE / "_out"
    tmp.mkdir(exist_ok=True)
    dxf = tmp / "plan_nounits.dxf"
    make_plan(dxf, insunits=0)
    cse.main([str(dxf)])
    r = json.loads((tmp / "plan_nounits.steel.json").read_text(encoding="utf-8"))
    assert r["drawing_units"] == "m" and "GUESSED" in r["drawing_units_note"]
    cse.main([str(dxf), "--units", "m"])
    r = json.loads((tmp / "plan_nounits.steel.json").read_text(encoding="utf-8"))
    assert r["drawing_units_note"] == "given with --units"


def test_normalize():
    n = cse.normalize_section
    assert n("W 12x26") == "W12X26"
    assert n("IPE-300") == "IPE300"
    assert n("hss 6 × 6 × 1/4") == "HSS6X6X1/4"
    assert n("PHR C 160x60x2,0") == "PHRC160X60X2.0"


def test_outline_columns_and_layer_sections():
    """mm drawing; columns as a rectangle and a circle with loose text; a beam
    whose section is in its layer name; an arc that must be skipped."""
    tmp = HERE / "_out"
    tmp.mkdir(exist_ok=True)
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(-150, -150), (150, -150), (150, 150), (-150, 150)], close=True,
                       dxfattribs={"layer": "COLUMNAS"})
    msp.add_text("TUBO 300x300x9", dxfattribs={"height": 100}).set_placement((200, 200))
    msp.add_circle((7000, 0), 110, dxfattribs={"layer": "COLUMNAS"})
    msp.add_text("HSS8.625X.322", dxfattribs={"height": 100}).set_placement((7200, 200))
    msp.add_line((0, 0), (7000, 0), dxfattribs={"layer": "S-BEAM-W16X31"})
    msp.add_arc((3500, 0), 3500, 0, 180, dxfattribs={"layer": "S-BEAM-W16X31"})
    dxf = tmp / "outline.dxf"
    doc.saveas(dxf)
    cfg = dict(cse.DEFAULT_CONFIG, section_aliases={"TUBO300X300X9": "HSS300X300X9"})
    r = cse.extract(dxf, cfg)
    cols = sorted((m for m in r["members"] if m["kind"] == "column"), key=lambda m: m["point"][0])
    beams = [m for m in r["members"] if m["kind"] == "beam"]
    assert [c["section"] for c in cols] == ["HSS300X300X9", "HSS8.625X.322"]
    assert cols[1]["point"][:2] == [7000.0, 0.0]
    assert len(beams) == 1 and beams[0]["section"] == "W16X31" and beams[0]["section_source"] == "layer name"
    assert r["summary"]["curved_segments_skipped"] == 1


if __name__ == "__main__":
    test_normalize()
    test_extract()
    test_units_guess_and_override()
    test_outline_columns_and_layer_sections()
    print("all tests passed")
