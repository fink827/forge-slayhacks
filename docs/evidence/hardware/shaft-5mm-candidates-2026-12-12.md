# 5 mm steel shaft candidates for the gearbox output (research, 2026-12-12)

Purpose: replace the "1018, 370 MPa, AZoM, no condition" output shaft with a purchased part whose
material and yield come from a source that was actually read. Research only; nothing bought, no
accounts, no forms. Pages were read in the built-in browser on 2026-12-12. "Not stated" means the
number is not on a page I read.

## Summary

| | A. KB-3D D-cut 5 mm | B. McMaster 1141T45 (17-4 PH H900 rod) | C. McMaster 1174K55 (17-4 PH linear shaft) |
|---|---|---|---|
| Form | D-cut, ground flat | plain round rod, precision ground | plain round linear shaft |
| Material / condition | DIN 100Cr6 bearing steel, "HRC60 double quenched (martensite)" | 17-4 PH, Heat Treatment Condition H900 | 17-4 PH; condition not stated |
| Yield | not on seller page; 2,050 MPa from an aggregator (weak) | 185 ksi = 1,275 MPa, Rolled Alloys datasheet (clear) | not stated; see notes |
| Cut needed | no (45/50/72 mm in stock) | yes (shortest is 1/2 ft = ~152 mm) | yes (shortest 100 mm) |
| Price | $3.29 | $19.08 (1/2 ft) | $12.73 (100 mm) |

## A. KB-3D "Linear Shaft - 5mm - Bearing Steel - D Cut - Multiple Lengths"

- Seller: KB-3D (Twinsburg, Ohio, US). Part number: not stated (the page gives only a length selector).
- URL: https://kb-3d.com/store/hardware/270-linear-shaft-5mm-bearing-steel-d-cut-multiple-lengths.html
- Diameter 5 mm, tolerance "-0.003 to -0.01 mm" as printed; length tolerance 0 to 0.3 mm.
- Lengths and D-cut depth: 45 mm (1 mm), 50 mm (1 mm), 60 mm (0.5 mm, sold out on the day), 72 mm (1 mm), 90 mm (depth not stated on the page), 160 mm (1 mm).
- Material: "DIN100CR6 bearing steel", "Hardness: Hrc60 - Double quenched (martensite)". Tempering temperature not stated.
- Yield / tensile on the seller page: not stated. Hardness HRC 60 is stated.
- Yield source I read: https://www.fabdigit.com/materials/steel-52100/q-t-60-64-hrc/ (52100 = 100Cr6 = SUJ2, "Q&T 60-64 HRC = quenched, low tempered ~150 C"): yield 2,050 MPa, tensile 2,400 MPa, elongation 1%.
  **Weak source.** FabDigit is a quoting site that says its numbers are "nominal handbook figures for design screening". The same page lists a compressive strength of 430 MPa and 93 HRB for this condition, which contradict the 2,050 MPa yield and the HRC 60-64 band, so the page is not internally consistent. I did not find a primary datasheet (ASTM A295, a mill sheet) giving yield at HRC 60. Searches turned up other sites with 415 MPa (annealed) and 1,700 to 2,100 MPa (hardened); I did not read those pages.
- Price $3.29 each (as shown, for the 45 mm default; per-length price not checked).
- **Flat extent is not stated.** The page gives the D-cut depth per length (1 mm for 45 mm) but neither where the flat starts nor how far it
  runs along the shaft. FORGE's gearbox models it from the gear's back face to the shaft's front end (the extent the gear's D-bore needs):
  that is an ASSUMPTION of the model, not a fact from this page, and must be confirmed with the seller before the build relies on it
  (the flat also sets the shaft stress: the flat is the weakest section).
- Easy to buy: yes, US stock, "Ready To Ship". It is the only candidate that is the right length and already D-cut for a grub screw.

## B. McMaster-Carr 1141T45, Tight-Tolerance High-Strength 17-4 PH Stainless Steel Rod, 5 mm, Heat Treatment Condition H900

- Seller: McMaster-Carr. Part number 1141T45.
- URL: https://www.mcmaster.com/1141T45/ (product detail is behind login; everything below is from the public category listing https://www.mcmaster.com/products/rotary-shafts/diameter~5-mm/ , read 2026-12-12).
- Diameter 5 mm, tolerance -0.013 to 0 mm, precision ground. Plain round, no flat.
- Lengths sold: 1/2 ft, 1 ft, 2 ft, 3 ft, 6 ft (the 4 ft column is blank). Shortest ~152 mm, so it has to be cut to 40-60 mm.
- Material and condition: 17-4 PH (also called 630), H900. Fabrication "Cold Drawn, Hot Rolled". Specs met ASTM A564, SAE AMS5643.
- Hardness: Rockwell C40 (McMaster rating "Hard"). Note that the Rolled Alloys sheet below gives HRC 44 for H900, so McMaster's C40 and the datasheet differ. I report both and do not reconcile them.
- Yield on the seller page: not stated per part. McMaster's text only says condition A "can be heat treated to boost their yield strength up to 170,000 psi", and describes H900 as "maximum strength, hardness, and wear resistance".
- Yield source I read: Rolled Alloys 17-4 datasheet, https://www.rolledalloys.com/wp-content/uploads/17-4_Data-sheet-rolled-alloys.pdf (page 2, "Representative Tensile Properties, Longitudinal Direction"): H900 ultimate 200 ksi, 0.2% yield 185 ksi (1,275 MPa), elongation 14%, Brinell 420 (Rockwell C44). These are representative values, not guaranteed minimums. The 170 ksi figure in McMaster's text and the AMS minimum for H900 (170 ksi) are lower; use 1,172 MPa if a minimum is wanted. The AMS minimum itself I did not read.
- Price: $19.08 (1/2 ft), $31.81 (1 ft). Easy to buy; needs a cut-off wheel or hacksaw (hard material) and a deburr.
- Stainless, so no rust; D-flat would have to be ground by the buyer.

## C. McMaster-Carr 1174K55, Corrosion-Resistant 17-4 PH Stainless Steel Linear Shaft, 5 mm x 100 mm

- Part number 1174K55 (also -56 at 200 mm, -57 at 300 mm). URL: https://www.mcmaster.com/1174K55/ (detail behind login; data from https://www.mcmaster.com/products/linear-shafts/diameter~5-mm/ , read 2026-12-12).
- Diameter tolerance -0.005 to 0 mm, hardness Rockwell C40, surface 10 microinch. Plain round. Price $12.73 (100 mm).
- Heat-treatment condition: not stated on the listing. Yield: not stated. Rolled Alloys' table puts C38 at H1025 (165 ksi yield) and C36 at H1075 (150 ksi); that would be an inference only and must not be used as the shaft's documented value unless McMaster confirms the condition.
- Shorter and cheaper than B but with no yield value; listed as a fallback.

## Seen but not chosen

- McMaster 6112K37 / 6112K38 etc., "Linear Motion Shaft, 1055 Carbon Steel, 5 mm Diameter, 200 mm Long" (title read; detail page requires login). Rockwell C59, tolerance -0.008 to 0, $12.49 at 200 mm. Yield not stated; 1055 hardened to C59 has no datasheet I read. Condition (induction vs through hardened) not stated.
- McMaster 6103N39 (low-carbon steel, cold drawn, precision ground, ASTM A108): yield "Not Rated", hardness "Not Rated". Gives no grounding.
- McMaster 8893K274 O1 tool steel 5 mm: yield 50,000 psi but annealed; the hardened value is not stated.
- GSF Promounts SKU 4080.SHSC05, 5 mm hardened chrome shaft, 45C induction hardened HRC 60-62, g6: https://gsf-promounts.com/product/5mm-diameter-hardened-steel-shaft/ . Minimum length 500 mm, priced in GBP (9.94 to 39.75), UK seller, page links a datasheet that I did not open. Not a convenient buy for a student.
- Misumi: no 5 mm table with yield or tensile found. A search result says its induction-hardened SUJ2-equivalent shafts are 58 HRC or more; I did not read the catalog page, so nothing is recorded.
- Pololu, ServoCity, OpenBuilds, SKF/NSK: not read in this session.
- MatWeb Carpenter 630 H900 page: blocked by a bot check, not read.

## Notes for the check

- The only yield with a clear, read source is 17-4 PH H900 (B). The only shaft that fits the gearbox without cutting is A, whose yield rests on a weak source.
- Hardened shafts at HRC 40-60 are brittle (FabDigit lists 1% elongation for 52100 at HRC 60-64; Rolled Alloys 14% for H900), so a yield-based safety factor overstates margin against fatigue and shock. The check should say so.

---

# Follow-up (2026-12-13): primary yield source for 100Cr6, and D-shaft search

## 1. Primary datasheet: Ovako Steel Navigator, 100Cr6 (read 2026-12-13)

- URL: https://steelnavigator.ovako.com/steel-grades/100cr6/ (Ovako is the steel maker; the page's "Similar designations" row lists SAE 52100, 1.3505, SUJ2S, SUJ2Z, GCr15).
- Table "Mechanical Properties", column "Yield strength min [MPa]" with the note "Rp0.2 * Reh, ** Rel". The property is the minimum 0.2% proof strength (Rp0.2), from a tensile test, not a compressive yield.
- Same figures for every variant listed (803D, 803F, 803N, 803P, 803Q, 803Z, 803A, 803J, 5620/802F):

| Condition | Yield min (Rp0.2) | Tensile | Elongation A5 | Hardness |
|---|---|---|---|---|
| +Q/T(m) quenched and tempered, martensitic | **1,700 MPa** | 2,300 MPa typical | 2% | 61 HRC typical |
| +Q/T(b) quenched and tempered, bainitic | 2,000 MPa | 2,200 MPa typical | 7% | 59 HRC typical |
| +C cold drawn (Dimension 24 < 190) | 740 MPa | 930 typical | 13% | 290 HB typical |
| +SA spheroidise annealed | 410 MPa | 700 typical | 27% | 210 HB typical |

- Not read: the meaning of the "Condition" codes beyond the table (an info icon explains them), the tempering temperature behind Q/T(m), and the specimen size. The "Q/T(m)" reading as martensitic is my reading of the "(m)" and of the 61 HRC value.
- This supersedes FabDigit's 2,050 MPa. It is a minimum, so conservative. It is above the 600 MPa needed for SF 2 at 298.5 MPa (SF = 1,700 / 298.5 = 5.7, my arithmetic).
- A PDF version (steelnavigator.ovako.com/steel-grades/100cr6/pdf?variantIDs=17) exists; I could not extract text from it, so only the HTML table is cited.
- Limit: this is Ovako's steel, tested in Ovako's heat treatment. A KB-3D shaft is not documented as Ovako steel, so using 1,700 MPa for it assumes its heat treatment reaches the same condition. The match is its stated "HRC60, double quenched (martensite)" against Ovako's 61 HRC typical for Q/T(m). That is an inference, not a seller statement.

## 2. 5 mm D-cut shafts with stated material and hardness

- **KB-3D** (candidate A above, re-read 2026-12-13 data is the same): DIN 100Cr6, HRC 60, "double quenched (martensite)". Tempering not stated. Whether it is through-hardened is not stated; for a 5 mm bar through-hardening is plausible given Ovako's note that hardenability corresponds to about 17 mm wall, but that is again an inference.
- **Misumi D-Profile Rotary Shafts** (https://us.misumi-ec.com/vona2/selector/rotary-shafts/d-profile-rotary-shafts/): the table has diameters 6 to 30 mm only, no 5 mm; materials are 1045 (JIS S45C) and 304 only; hardness "Not Rated". Not usable. A Misumi search for "D-cut shaft 5mm" returned only shaft collars and this family.
- **ServoCity**: its 5 mm shaft listings (stainless, "Rockwell 83B" per a search summary) are round; its D-shaft is 6 mm. I did not open those pages, so nothing is recorded as read. Pololu, Actobotics and OpenBuilds: not found with a 5 mm D-shaft in the searches I ran; not read.

## 3. Alternatives: 5 mm D-shaft in 17-4 PH or 416/420

- None found. Searches returned round 5 mm 17-4, 420 and 440C stock only (McMaster, as in B and C above), and D-profile stainless in 303 (Midway, a search summary I did not read). For 17-4 H900 the read datasheet (Rolled Alloys, 185 ksi = 1,275 MPa) already clears 600 MPa, but the D-flat would have to be ground by the buyer on a rod of HRC 40-44.

## Recommendation

KB-3D "Linear Shaft - 5mm - Bearing Steel - D Cut", 50 mm length (1 mm D-cut depth), part number not stated by the seller (the length is picked from a selector), https://kb-3d.com/store/hardware/270-linear-shaft-5mm-bearing-steel-d-cut-multiple-lengths.html : DIN 100Cr6 at HRC 60 "double quenched (martensite)"; yield 1,700 MPa minimum Rp0.2 for the matching quenched-and-tempered martensitic condition, Ovako, https://steelnavigator.ovako.com/steel-grades/100cr6/ . State in the check that the yield belongs to Ovako's steel in that condition and the match to the KB-3D shaft is by stated hardness; elongation for this condition is 2%, so brittle failure is the concern, not yielding.
