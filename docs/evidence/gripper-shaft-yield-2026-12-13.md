# Aluminium 6061-T6 yield for the gripper's pivot shaft: sources read, 2026-12-13

`backend/forge/materials.py` gives `al6061` ("Aluminium 6061-T6") these values, with no source recorded:
- yield 276 MPa;
- tensile 310 MPa;
- E 68,900 MPa;
- ν 0.33.

The gripper's Shaft stress check uses the 276 MPa. On the live site (rc21, `[revision omitted]`) the check reads von
Mises 31.5 MPa and safety factor 8.76, and says the yield is "a typical value; no source or condition is
recorded for it". This note looks for a source that was actually read. It changes no code; `materials.py`
belongs to another session.

## What was read

| Source | URL | Read | Value | Temper stated? |
|---|---|---|---|---|
| AZoM, "Aluminium / Aluminum 6061 Alloy (UNS A96061)", editorial feature dated Sep 27 2012 | https://www.azom.com/article.aspx?ArticleID=6636 | 2026-12-13, in the in-app browser | Mechanical properties table: yield strength **276 MPa (40000 psi)**, tensile 310 MPa (45000 psi), shear 207 MPa, fatigue 96.5 MPa, elastic modulus 68.9 GPa, Poisson's ratio 0.33, elongation 12-17 %, Brinell 95 | **No.** The table gives no temper. The text around it mentions the O, T4 and T6 tempers, but does not tie the table to any of them. |
| Wikipedia, "6061 aluminium alloy", section 6061-T6 | https://en.wikipedia.org/wiki/6061_aluminium_alloy | 2026-12-13, in the in-app browser | T6: yield "at least 240 MPa (35 ksi)", "more typical" 270 MPa (39 ksi); tensile at least 290 MPa, typical 310 MPa. The typical values cite footnote 10, "Material Properties Data: 6061-T6 Aluminum"; the minimums sit beside footnotes to ASTM B209 and B221 | Yes, T6 |
| MakeItFrom, "6061-T6 Aluminum" | https://www.makeitfrom.com/material-properties/6061-T6-Aluminum | 2026-12-13, in the in-app browser | Tensile strength: yield (proof) **270 MPa (39 x 10³ psi)**, UTS 310 MPa, E 69 GPa, ν 0.33 | Yes, T6 |
| ASM Aerospace Specification Metals (MatWeb) | https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=ma6061t6 | 2026-12-13 | Not read: the host did not answer, twice | - |
| MatWeb | https://www.matweb.com/search/DataSheet.aspx?MatGUID=1b8c06d0ca7c456694c7777d9e10be5b | 2026-12-13 | Not read: Cloudflare bot check (HTTP 403). Not bypassed. | - |

Not tried: the Aluminum Association's standards (sold, not free) and mill datasheets. None had been found
by the time this was written.

## Result

- **276 MPa has a read source: AZoM ArticleID=6636.** Every value in `materials.py` for `al6061` matches
  that table exactly: 276 yield, 310 tensile, 68.9 GPa, 0.33. **That table states no temper**, the same
  situation as the steel 1018 entry (also AZoM).
- No source that was read gives 276 MPa with T6 named next to it. Both readable sources that do name T6
  give a **typical yield of 270 MPa**. Wikipedia also gives a **minimum of 240 MPa**, beside its ASTM
  footnotes. I did not read those ASTM standards.
- What this does to the gripper's verdict: it uses only the ratio of yield to stress (31.5 MPa on the live
  site).

  | Yield | Source | Safety factor | Verdict (2 or more asked) |
  |---|---|---|---|
  | 276 MPa | as now | 8.76 | pass |
  | 270 MPa | typical T6 | 8.57 | pass |
  | 240 MPa | T6 minimum | 7.62 | pass |

  The verdict does not depend on which of these is used.

## Suggested wording for whoever owns `materials.py` (not applied here)

A `yield_source` like the steel's:

> "AZoM, Aluminium / Aluminum 6061 Alloy (UNS A96061), https://www.azom.com/article.aspx?ArticleID=6636,
> read 2026-12-13: yield 276 MPa, tensile 310 MPa, with no temper stated in its table (6061-T6 typical
> values elsewhere are 270 MPa; Wikipedia gives a T6 minimum of 240 MPa)"

The other choice is to change the value to 240 MPa as a stated T6 minimum. That would need the ASTM table
itself to be read first.
