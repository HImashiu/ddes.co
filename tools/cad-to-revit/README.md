# CAD steel → Revit

This tool turns a steel framing plan drawn in AutoCAD into native Revit structural
framing and columns, with the right family type, so nobody has to redraw them.

```
plan.dwg / plan.dxf ──► cad_steel_extract.py ──► plan.steel.json (+ .csv to check)
                                                     │
                     Revit (pyRevit button "Steel from CAD") ◄┘ ──► beams + columns
```

## What it reads

| In the drawing | Becomes |
|---|---|
| Lines and polylines on beam layers (`*VIGA*`, `*BEAM*`, `*CORREA*`, `*VIGUETA*`, …) | Beams. A polyline that runs through several columns is split at each column. |
| Blocks, circles or small closed outlines on column layers (`*COLUMNA*`, `*COLUMN*`, …) | Columns at the block insertion point or the centre of the outline, with its rotation |
| Section tags: text, mtext, multileaders, block attributes, or a section in the layer name (`S-BEAM-W16X31`) | The member's section. A leader whose arrow touches the beam wins. Otherwise the nearest tag within 1.5 m that runs along the beam wins. |

It recognises W, HSS, IPE/IPN/HEA/HEB/HEM/UPN, C/MC/HP/WT, angles, and local names
(PHR, PER, TUBO, PTE…). Units come from the drawing; if the drawing doesn't say,
pass `--units m` (or `mm`, `cm`, `in`, `ft`).

It ignores grids, dimensions, curved members (they are counted and reported) and
anything shorter than 300 mm.

## Step 1: extract (on any PC with Python)

```
pip install ezdxf
python cad_steel_extract.py "Planta acero N+4.20.dxf"
```

- **DWG:** save as DXF from AutoCAD. Alternatively, install the free
  [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter)
  and pass the `.dwg` straight in.
- **Office layer names:** run `python cad_steel_extract.py plan.dxf --list-layers` to see the
  layers, then copy `config.example.json`, edit the layer names and section aliases, and run
  `python cad_steel_extract.py plan.dxf --config ddes.json`.
- **Check before Revit:** open `plan.steel.csv` in Excel. `section_source` and
  `label_distance_mm` show where each section came from. Members with an empty
  section, or a tag that is far away, are the ones to look at.

## Step 2: place in Revit

One-time setup: install [pyRevit](https://github.com/pyrevitlabs/pyRevit) and add the
`revit/` folder as a custom extension path (pyRevit → Settings → Custom Extension
Directories). This adds a **DDES** tab with a **Steel from CAD** button.

Each time:

1. Load the steel families whose type names match the sections (e.g. `W12X26`,
   `IPE300`). Spacing, case and hyphens don't matter.
2. Open the structural plan of the level the steel goes on.
3. Click **Steel from CAD** and pick the `.steel.json`.

The result:

- Beams are placed on that level. Columns go from that level up to the next
  level (or down from the level below; see `columns_go`).
- Each element gets `CAD-IMPORT <id> <section>` in Comments. The whole run is
  one Ctrl+Z.
- If a section has no type loaded, the member is still placed with a fallback
  type and Comments says `TYPE NOT LOADED`, so you can filter for those and
  swap the type. Set `missing_type` to `"skip"` to leave them out instead.
- A `plan.steel.revit-log.csv` records each member's result.

The settings at the top of `script.py` (`SETTINGS`) also cover:

- **Origin and rotation:** `offset_x_mm`, `offset_y_mm` and `rotation_deg`.
  With all three at 0, the CAD origin lands on Revit's internal origin, the
  same as Origin to Origin.
- **Column direction:** `columns_go`.
- **Fallback types:** the fallback beam and column types.
- **Name mapping:** `section_map`, for CAD names that differ from Revit type
  names.

## Tests

```
python tests/test_extract.py          # builds sample plans and checks the extraction
python tests/test_revit_script_mock.py   # runs the Revit script against a fake Revit API
```

The Revit script was checked against a mock of the Revit API and for IronPython 2.7
syntax, but not yet in Revit itself. Try it first on a copy of a model.

## Limits

- Plans only. Braces and members drawn in elevation, and sloped or curved members,
  are not placed.
- Beams are drawn as single lines. If the plan shows both flanges as two
  parallel lines, both are read as beams. Put one of them on an ignored layer.
- A tag is assigned to the closest beam. A single "TYP." tag for a whole bay
  only labels the beam next to it. The rest come out without a section and
  show up in the CSV.
