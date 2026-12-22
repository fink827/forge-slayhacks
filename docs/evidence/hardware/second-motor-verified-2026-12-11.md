# Second motor: values checked against sources

Timeline: the original read was 2026-12-10 (the research note). First verification pass 2026-12-11. Second pass 2026-12-13, covering only the pages named under "Re-read 2026-12-13" at the end.

Checked the research note on the second motor (an internal note, not included in this copy) against the named sources, first verification pass 2026-12-11.
That note added no library item and no code.

Method: the StepperOnline pages and SVG drawings return HTTP 403 to the automated fetcher, so they were opened in the in-app browser. Page text, the SVG text labels, and the torque-curve "Show data table" were read there. Pololu was read with the fetcher. Nothing was estimated.

## 17HS24-2104S (recommended)

| Value | Source value | Verdict |
|---|---|---|
| flange 42.3 MAX | drawing: 42.3MAX | matches |
| bolt square 31 ± 0.2 | drawing: 31±0.2 | matches |
| pilot Ø22 (0/-0.05) | drawing: Ø22, 0, -0.05 | matches |
| pilot height 2 ± 0.25 | drawing: 2±0.25 | matches |
| 4-M3, depth 4.5 MIN | drawing: 4-M3 DEPTH 4.5MIN | matches |
| body 60 MAX | drawing 60MAX; page "Body Length: 60mm" | matches |
| shaft Ø5 (0/-0.012) | drawing; page "Φ5mm" | matches |
| shaft length 24 ± 1 | drawing 24±1; page 24mm | matches |
| flat across 4.5 ± 0.1 | drawing 4.5±0.1 | matches |
| flat length 15 ± 0.25 | drawing 15±0.25; page "D-cut Length: 15mm" | matches |
| lead length 500 ± 10 | drawing 500±10; page 500mm | matches |
| mass 500 g | page "Weight: 500g" | matches |
| holding torque 76 N·cm | page title, description, key specs all 76; URL says 65 | matches (URL is the odd one out; page text says 76 three times; same-series list shows 76) |
| rated current 2.1 A, step 1.8° | page | matches |
| 1.6 Ω, 3 mH ± 20 % | page | matches |
| rotor inertia | not on page | not in the source (note correctly says blank) |
| price $13.24, +$4.27 US, US in stock | page | matches |
| torque curve (10 points, 100 rpm 51.2 … 1000 rpm 14.5 N·cm), DM542T, 24 V, 2.2 A peak, 1600 pulses/rev | data table identical | matches |

## 17HS15-1504S-X1

| Value | Source value | Verdict |
|---|---|---|
| flange 42.3; bolt 31 ± 0.1; pilot Ø22 (0/-0.05); pilot height 2; 4-M3 depth 4.5 MIN; body 40 MAX; shaft Ø5 (0/-0.012) × 24 ± 1; flat 4.5 ± 0.1 × 15 ± 0.25 | drawing labels identical | matches |
| body 40 mm vs "39" in title/URL | Specifications list "Body Length: 40mm" and drawing 40MAX; on-page heading says 40mm; the URL and the HTML page title say 39mm (seen 12-11 and 12-13) | matches the spec; the title/URL discrepancy is as the note says |
| 280 g, 45 N·cm, 1.5 A, 2.3 Ω, 4.4 mH, 1.8° | page | matches |
| US Backorder | page | matches |
| price $9.13 | page | matches |
| +$3.59 US shipping | page, re-read 2026-12-13 | matches |
| torque curve, DM320T 24 V 1.5 A peak, 200 pulses/rev, 11 points | data table identical | matches |

## 17HS16-2004S1

| Value | Source value | Verdict |
|---|---|---|
| flange 42.3; bolt 31 ± 0.1; pilot Ø22 × 2; M3 depth 4.5 MIN; body 40 MAX; shaft Ø5 × 23 ± 1; flat 4.5 ± 0.1 | drawing identical | matches |
| drawing has no flat length | none on the drawing | matches |
| D-cut 21 mm, 310 g, 45 N·cm, 2 A, 1.3 Ω, 2.6 mH | page | matches |
| price $9.13, +$3.50, US Backorder | page | matches |
| torque curve, DM542T 24 V 2.05 A, 2000 pulses/rev, 11 points | data table identical | matches |

## Pololu #2267

| Value | Source value | Verdict |
|---|---|---|
| 1.68 A per coil, 3.7 kg·cm (51 oz·in), 285 g, body 38 mm, flat 0.5 mm, $35.12 | page text | matches |
| "likely out of stock" | page shows "Add to cart" (backorders allowed) and a "Get stock notification" link; no quantity | not supportable; note now states only what the page shows |
| drawing values (flange 42.3, bolt 31 ± 0.2, pilot, depth, shaft 24 ± 1, no flat length) | drawing is a JPEG; not readable here | not checked |

## Not re-checked

SparkFun ROB-09238 and Adafruit #324 (both rejected candidates, not used for any value): not re-opened.

## Result

Every value for the recommended motor (17HS24-2104S) matches its source. One text claim (Pololu stock) differed and is fixed. Items not checked are listed above; none feeds the recommended motor.

## Re-read 2026-12-13 (second pass)

Pages re-read on 2026-12-13, exactly these:
- StepperOnline 17HS24-2104S page and its SVG drawing (including its torque data table);
- StepperOnline 17HS15-1504S-X1 page and its SVG drawing;
- StepperOnline 17HS16-2004S1 page and its SVG drawing;
- Pololu #2267 page.

Page specs, drawing labels, US stock, prices and US shipping were unchanged from the tables above.

Not re-read on 2026-12-13, or not verifiable:
- the 17HS15 and 17HS16 torque tables (last read 2026-12-11);
- the Pololu drawing (JPEG, unreadable on 12-11 and 12-13): its dimensions in the note are marked unconfirmed;
- SparkFun ROB-09238 and Adafruit #324 (not reopened);
- Pololu #1200 (not read).

URLs are the ones named in the research note.
