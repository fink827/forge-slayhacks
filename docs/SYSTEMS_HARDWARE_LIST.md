# FORGE Systems robot base: hardware list and Lewis-table check

Research only, done 2026-12-07; the design's parts and screws were read again from a fresh build on 2026-12-08. Nothing was bought, no account was created, nothing was put in a cart. Prices are what the seller's page showed on 2026-12-07 (USD, before tax). "Not confirmed" means I could not see the price on the seller's page and the number must not be trusted.

FORGE checks the mechanical design only. Whether the electronics below work together has not been checked by FORGE or tried.

## 1. Shopping list for the two-wheel robot base

### What the design itself specifies

From `view.bom()` on a fresh build of `examples.robot_chassis()` at `[revision omitted]`, 2026-12-09:

| BOM item | Qty | Notes |
|---|---|---|
| Deck (PETG, printed) | 1 | 154.74 g |
| Front skid (PETG, printed) | 1 | 2.09 g |
| Rear skid (PETG, printed) | 1 | 2.09 g |
| Motor bracket (PETG, printed) | 2 | 21.83 g each |
| Wheel (PETG, printed) | 2 | 53.16 g each |
| ISO 4762 M3×8 | 8 | purchased |
| ISO 4762 M3×10 | 4 | purchased |
| ISO 4762 M3×12 | 2 | purchased |
| ISO 4026 M3×6 set screw, flat point | 2 | purchased; one clamps each wheel on its motor shaft, tightened with a 1.5 mm hex key |
| StepperOnline 17HS19-2004S1 stepper | 2 | purchased |

Printed PETG total, as solid plastic: **308.9 g** (the BOM rows added up). With 3 perimeters and 20 % infill the package's `PRINTING.md` estimates about 193 g of filament, without supports, brims or failed prints.

**The wheel redesign of 2026-12-08 is merged.** It prints without supports by FORGE's print check (not sliced, not printed). The set screws and the screw list did not change; each wheel went from 53.37 to 53.16 g.

**Printers**: the Prusa XL, MK4 and Core One and the Ultimaker 2+ Extended and 3 print PLA, and the 170 × 120 mm deck fits all of them. The example stays PETG; PLA is a change of material when it is built. In PLA 8 of 9 checks pass, as in PETG (the ninth, Torque through the flats, warns), and the lowest safety factors at the highest point are about 8 (deck) and 5 (left bracket), where 2 is asked (runs of 2026-12-08). **Heat is not covered:** FORGE's table gives PLA 55 °C and PETG 70 °C, and the brackets are screwed to motors that get warm.

The design does not include the electronics needed to make it move: drivers, controller, power and wiring. They are added below.

### First order (no printed parts, no screws)

Rows 1 (US warehouse), 2, 3, 4, 8, 9 and 14 below: **$125.57** before shipping. Row 16, the AC-rated rocker switch, is dropped. Check these before ordering:

- **Is the shield assembled? (row 4)** RobotShop's and Elecrow's pages both call it a "kit" with "bigger solder pads making it easier to assemble". Elecrow's photos show a finished board, front and back. Neither page says which one arrives. **Ask the seller first:** an unsoldered kit is not a beginner's job. Elecrow's own price is $20.00 (RobotShop $28.36), shipping not read.
- **Driver revision (row 2):** two buyers' reviews on BTT's store name V1.3. Its schematic matches V1.2 in everything the build guide relies on.
- **Also needed:** the 12 V line and arm button below; a USB A-to-B cable if there is none at home (SparkFun CAB-00512, 6 ft, $5.50, in stock; too short to follow a 3 m run unless the laptop moves along); heat sinks, unless the drivers come with them (not stated on the store page).
- **Not settled by any page read:** the plug on the free end of the motor's cable.

### 12 V line and arm button: $21.94

Added 2026-12-08. Prices and stock were read on the sellers' pages that day, before shipping. No soldering and no crimping. The build guide, section 6, has the wiring, the fuse calculation and the test.

| Item | DC rating as the page states it | Seller | Price | Qty | Total |
|---|---|---|---|---|---|
| On/off toggle switch, NAPA 786100, screw terminals, ½ in hole | 35 A at 12 V DC | [Surplus Center 500870](https://surpluscenter.com/spst-35-amp-toggle-switch-chrome-handle-napa-786100-500870/), 3,056 in stock | $3.99 | 1 | $3.99 |
| In-line ATC/ATO fuse holder, 12 in loop of 18-gauge wire | **none given for the holder** | [Powerwerx IFH-18-02](https://powerwerx.com/atc-ato-inline-fuse-holder-18-gauge-red), in stock | $2.19 | 1 | $2.19 |
| 3 A ATO blade fuse (one, and two spares) | 32 V DC, interrupts 1000 A | [Powerwerx FUS-ATO-3](https://powerwerx.com/atc-ato-blade-type-fuses), in stock | $0.39 | 3 | $1.17 |
| 18 AWG red/black zip cord, 25 ft | 600 V AC, 80 °C; no current rating given | [Powerwerx Wire-RB-18-25](https://powerwerx.com/red-black-bonded-zip-cord), in stock | $8.89 | 1 | $8.89 |
| Push button, 12 mm, momentary (5 V signal only) | rating not read | [SparkFun COM-09190](https://www.sparkfun.com/momentary-pushbutton-switch-12mm-square.html), in stock | $0.75 | 1 | $0.75 |
| Mini breadboard, red | not needed | [SparkFun PRT-12044](https://www.sparkfun.com/breadboard-mini-modular-red.html), in stock, marked down from $4.50 | $1.25 | 1 | $1.25 |
| Jumper wires, male-female, 6 in, 20 pack | not needed | [SparkFun PRT-12794](https://www.sparkfun.com/jumper-wires-connected-6-m-f-20-pack.html), in stock | $2.75 | 1 | $2.75 |
| 10 kΩ resistors, 20 pack (test load; spare pull-up) | 1/6 W; 0.014 W in the test | [SparkFun COM-11508](https://www.sparkfun.com/resistor-10k-ohm-1-6th-watt-pth-20-pack.html), in stock | $0.95 | 1 | $0.95 |

- **Three sellers.** SparkFun is already in the first order; Surplus Center and Powerwerx are new, and their shipping charges were not read. They may cost more than the parts. An auto-parts shop has all of the 12 V items: ask for a toggle marked **12 V DC, 10 A or more**, with screw terminals, and an ATC holder with 16 or 18 gauge wire. Surplus Center says to allow 7 to 10 working days.
- **Not bought: a cut-off, a pull-up resistor.** On paper the drivers do both (build guide, section 6). That is not yet confirmed on the bench: build guide, test 6C and section 7.
- **Not bought: a capacitor.** The shield's photo shows four. If yours are under 100 µF or 25 V, one of 100 µF, 25 V or more is needed; SparkFun's (COM-00096, $0.50) was on backorder and its 1000 µF one out of stock.
- **Rejected switches:** in-line barrel-plug switches (Adafruit says theirs is rated 2 A at 125 V and "probably" good for 5 A at 12 V); the covered "20 A" toggle (Adafruit advises 1 to 2 A at most); the Powerwerx panel switch (15 A at 12 V DC, $9.99: fine, but dearer and with push-on terminals).

**Read for the power decision, 2026-12-08:** TMC2209 datasheet rev. 1.09, as archived from analog.com (pages 9 to 16, 74 to 79); BTT's V1.2 and V1.3 schematics and manuals on GitHub, and its wiki; Arduino's UNO Rev3 schematic and datasheet; Mean Well's GST60A sheet (12 V ± 3 %, overload 105 to 150 %); Littelfuse's ATO sheet (257 series, at Farnell); [Watterott's pages](https://learn.watterott.com/silentstepstick/pinconfig/) on powering such modules; a [CMU course page](https://courses.ideate.cmu.edu/16-375/f2024/text/hardware/cnc-shield.html) with the shield's V3.xx schematic (not V3.51). **Refused or failed:** DigiKey, Jameco, Del City, McMaster's product tables, Littelfuse's site, StepperOnline (so no motor inductance).

### Itemised list (candidates)

| # | Item | Seller | Price seen | Qty | Line total | URL |
|---|---|---|---|---|---|---|
| 1 | StepperOnline 17HS19-2004S1, NEMA 17, 59 Ncm, 2.0 A, 1 m cable | StepperOnline (maker) | $9.62 each (China warehouse); US warehouse adds +$3.47 each, so $13.09 | 2 | $26.18 (US warehouse) / $19.24 (China) | https://www.omc-stepperonline.com/nema-17-bipolar-59ncm-84oz-in-2a-42x48mm-4-wires-w-1m-cable-connector-17hs19-2004s1 |
| 2 | BIGTREETECH TMC2209 stepper driver, "1PC" option. The page says "Up to 2.0A RMS / 2.8A peak" | BIQU (BTT's own store) | $7.89 each (marked down from $9.99) | 2 | $15.78 | https://biqu.equipment/products/btt-tmc2209-stepper-driver |
| 3 | Arduino UNO Rev3 | Arduino US store (maker) | $27.60 | 1 | $27.60 | https://store-usa.arduino.cc/products/arduino-uno-rev3 |
| 4 | Elecrow Arduino CNC Shield V3.51. Takes two StepStick/Pololu-format drivers, so no hand wiring of the drivers; pinout and orientation still to be checked on the board. The page does not say whether drivers are included | RobotShop | $28.36 | 1 | $28.36 | https://www.robotshop.com/products/elecrow-arduino-cnc-shield-v351-grbl-v09-compatible |
| 5 | 18-8 stainless socket head screw M3×0.5×8 mm (91292A112), pack of 100 | McMaster-Carr | $6.46 / 100 | 1 pack (need 8) | $6.46 | https://www.mcmaster.com/91292A112/ |
| 6 | Same screw, M3×10 mm (91292A113), pack of 100 | McMaster-Carr | $7.11 / 100 | 1 pack (need 4) | $7.11 | https://www.mcmaster.com/91292A113/ |
| 7 | Same screw, M3×12 mm (91292A114), pack of 100 | McMaster-Carr | $7.11 / 100 | 1 pack (need 2) | $7.11 | https://www.mcmaster.com/91292A114/ |
| 8 | Mean Well GST60A12-P1J, 12 V 5 A (60 W) brick, 5.5/2.1 mm plug | Bravo Electro | $19.40 | 1 | $19.40 | https://bravoelectro.com/gst60a12-p1j.html |
| 9 | US IEC C13 mains cord for it (PCR-B3US-183C). Needed because the brick has a C14 inlet and the page lists no cord as included | Bravo Electro | $4.50 | 1 | $4.50 | same page, "Frequently Bought Together" |
| 10 | Admiral 2200 mAh 3S 11.1 V 35C LiPo, XT60, 178 g (for running untethered) | Motion RC | $23.99 (from the page's price element, `data-list-price` 23.99) | 1 | $23.99 | https://www.motionrc.com/products/admiral-2200mah-3s-11-1v-35c-lipo-battery-with-xt60-connector-epr22003x6 |
| 11 | ToolkitRC M6 balance charger, 1–6S, 150 W, DC input 7–28 V (meant to run off item 8; the plug, and how much of its power a 60 W brick can feed, were not checked) | Esprit Model | $37.00 | 1 | $37.00 | https://www.espritmodel.com/toolkitrc-m6-multifunction-charger-balancer-servo-signal-tester-6s-10a-150w.aspx |
| 12 | Premium female/female jumper wires, 40 × 3" | Adafruit (794) | $3.95 | 1 | $3.95 | https://www.adafruit.com/product/794 |
| 13 | Premium male/male jumper wires, 40 × 6" | Adafruit (758) | $3.95 | 1 | $3.95 | https://www.adafruit.com/product/758 |
| 14 | DC barrel jack adapter, female 5.5/2.1 mm to screw terminals, 10 A | SparkFun (PRT-10288) | $3.75 | 1 | $3.75 | https://www.sparkfun.com/products/10288 |
| 15 | XT60 male/female pair (for the battery lead; solder your own wire) | Pololu (#2175) | $2.95 | 1 | $2.95 | https://www.pololu.com/product/2175 |
| 16 | ~~Rocker switch, SPST, 10 A at 125 VAC~~ **Dropped:** no DC rating. Use the toggle under "12 V line and arm button" | SparkFun (COM-11138) | $0.75 | 0 | $0.00 | https://www.sparkfun.com/products/11138 |
| 17 | 22 AWG solid hook-up wire, 6 × 25 ft spools | Adafruit (1311) | $15.95 | 1 | $15.95 | https://www.adafruit.com/product/1311 |
| 18 | Prusament PETG Jet Black, 1 kg, 1.75 mm (the amount needed is above) | Prusa (maker) | $25.49 | 1 | $25.49 | https://www.prusa3d.com/product/prusament-petg-jet-black-1kg/ |
| 19 | Set screw M3×6, ISO 4026 / DIN 913 (flat point) | not chosen | not priced | 2 | not priced | |
| 20 | 1.5 mm hex key (L-key), for the set screws | not chosen | not priced | 1 | not priced | |
| 21 | 2.5 mm hex key, for the M3 socket screws | not chosen | not priced | 1 | not priced | |

**Total for the priced rows above: $259.53**, with the motors shipped from StepperOnline's US warehouse. Shipping is extra; see below. The unpriced rows, 19 to 21, and the "12 V line and arm button" parts ($21.94) are not in it.

### Tethered option: $95.85 in priced items, before shipping

This version is tethered to the 12 V brick with no battery, the school supplies the filament, and the drivers are wired by hand instead of on a shield.

| Item | Line total |
|---|---|
| 2 × motor, China warehouse | $19.24 |
| 2 × BTT TMC2209 | $15.78 |
| Raspberry Pi Pico, SparkFun DEV-17829, $4.60 (https://www.sparkfun.com/raspberry-pi-pico.html). The page showed both "In stock" and "Backorder". It comes without headers, so it needs soldering. The TMC2209 accepts 3.3 V logic | $4.60 |
| 3 McMaster screw packs | $20.68 |
| Mean Well brick + cord | $23.90 |
| F/F and M/M jumpers | $7.90 |
| Barrel jack adapter | $3.75 |
| PETG | $0 (school) |
| **Total** | **$95.85** |

This version leaves some things unpriced:
- The 2 set screws and the two hex keys (rows 19 to 21 above).
- The 12 V line: switch, fuse, holder and cord, $16.24 above. The build guide's power decision was worked out for the UNO and shield, not for a Pico.
- A breadboard or perfboard to mount the drivers and Pico on.
- Sockets to hold the drivers.
- A 100 µF electrolytic capacitor across the motor supply at each driver. Stepper driver makers commonly recommend one; I did not price it.

The Uno and CNC shield from the full list can replace the Pico and the hand wiring. That adds about $51.

### Driver choice and current limits

The motor is rated 2.0 A per phase. These are the current limits each seller's page states:

| Driver | Seller | Price seen | Current limit as the page states it | Module format fits the shield? (electrically not checked) |
|---|---|---|---|---|
| **BTT TMC2209** (recommended) | BIQU | $7.89 | "Up to 2.0A RMS / 2.8A peak" | Yes (StepStick format) |
| Pololu A4988 (#1182) | Pololu | $8.95 | About 1 A without a heat sink; 2 A per coil "with sufficient additional cooling" | Yes |
| Pololu A4988 Black (#2128) | Pololu | $9.95 | About 1.2 A without a heat sink; 2 A maximum | Yes |
| Pololu DRV8825 (#2133) | Pololu | $15.95 | About 1.5 A without a heat sink; up to 2.2 A with cooling | Yes |
| Pololu DRV8434 (#3762) | Pololu | $10.95 | About 1.2 A continuous, 2 A peak | Yes (Pololu format) |
| Pololu TB67S279FTG (#3098) | Pololu | $11.75 | About 1.1 A continuous, 2 A peak | Not checked |
| Pololu TB67S128FTG (#2998) | Pololu | $16.95 | About 2.1 A continuous without a heat sink, 5 A peak | Probably not (larger board); not confirmed |
| Pololu MP6603 (#5690) | Pololu | $14.95 | About 2 A without a heat sink (2.2 A at 12 V in Pololu's test), 4 A peak | Probably not (larger board); not confirmed |

Why the TMC2209 is recommended:
- Its stated limit, 2.0 A RMS (2.8 A peak), is above what this motor should be given.
- It comes in the StepStick format the shield takes.
- It had the lowest price in the table above.

Fit a heat sink if the module doesn't come with one.

**Current setting, corrected 2026-12-08.** This list used to suggest 1.5–1.8 A RMS. That is 2.1–2.5 A peak (RMS × √2). The maker's page says 2.0 A per phase; whether that is RMS or peak was not found. Until it is, keep the peak at or below 2.0 A, which is 1.4 A RMS, and start lower. From BTT's manual for the V1.2 module (V1.3 has the same circuit) (0.11 Ω sense resistors): I_RMS = Vref / √2, and the factory setting is about 0.9 A. So 1.4 A RMS is Vref 2.0 V, as an upper limit and not a target. Which revision the store ships was not read: check the board first. The person building it sets the final value, watching how warm the motors and drivers get.

### Wiring facts read at the makers, 2026-12-08

- **Motor:** A+ black, A− green, B+ red, B− blue; 1.6 Ω per phase. The M3 holes are at least 4.5 mm deep. 48 mm (length) and 42.3 mm (flange) are maxima. The drawing that opened carries no number, so "DWG A0842 rev 0", which FORGE quotes, was not confirmed.
- **Driver (BTT TMC2209 V1.2):** 2 A RMS, 2.8 A peak, motor supply 4.75 to 28 V. MS1/MS2 both low is 1/8 step, both high 1/16; BTT's own files disagree on the two mixed settings.
- **Shield:** listed for 12 to 36 V, but the driver's 28 V is the limit. **Not confirmed:** schematic and jumper table. Elecrow's photo shows − and + marked at the power terminal. Check them on the actual board with a meter before plugging in a driver. The usual pins (X 2/5, Y 3/6, enable 8) come from the GRBL firmware, not from a shield document.
- **Arduino UNO Rev3:** VIN takes 7 to 12 V. The plan is to power it over USB and keep the motor supply off it.

### Power sizing

Winding loss per motor, two phases of 1.6 Ω: 6.4 W at 2.0 A peak (1.41 A RMS), 12.8 W at 2.0 A RMS. Driver losses, mechanical output and other loads come on top.

- **12 V 5 A brick (60 W):** more than the winding loss of both motors in either case; not tried. FORGE's drive check uses the maker's torque curve, measured at 24 V with another driver (DM542T). The torque at 12 V with these drivers is not known.
- **3S LiPo (11.1 V nominal, 12.6 V full):** within the TMC2209's supply range. 2.2 Ah at an assumed steady 2.5 A is about 53 minutes on paper, less in use. The charger connection and wiring were not checked. Charge it with a balance charger, on a fire-safe surface or in a LiPo bag.

### Screws

A fresh build has 16 screws: 14 socket head screws (8 × M3×8, 4 × M3×10, 2 × M3×12) and 2 set screws (M3×6).

Each McMaster socket screw size comes only in packs of 100, so the 14 cost $20.68 as three packs, with 286 left over. The set screws and their 1.5 mm hex key are not priced. McMaster lists the socket screws as ISO 4762 / DIN 912.

A boxed hobby assortment would likely be cheaper:
- Home Depot listed a 550-piece M3 DIN 912 stainless kit in a box at about $17.73, according to a search snippet. That price is **not confirmed**: the page blocked the read.
- Amazon kits were not readable at all.

Before ordering any kit, check that it includes 8, 10 and 12 mm lengths.

### Shipping to the US (what the pages showed)

| Seller | What the page showed |
|---|---|
| StepperOnline | US warehouse option adds **+$3.47 per motor**. Ships within 24 hours. The shipping charge itself was not shown. The page also has an "Educational Sponsorship" link, which may be worth asking about as a student; not explored. |
| BIQU | "Free Shipping on Orders Over $59". Two drivers ($15.78) are under that. Shipping cost below $59 not shown. |
| Prusa | Offers a "Buy from US warehouse" option, described as free US delivery. |
| Motion RC | "Free shipping over $99" with an unexplained asterisk. |
| Pololu | "Free shipping in USA over $75". Only optional items on this list come from Pololu. |
| Arduino, RobotShop, McMaster, Bravo Electro, Adafruit, SparkFun, Esprit | Shipping cost not shown on the product page. |

The totals above exclude shipping. Expect several separate shipping charges, because the priced full list uses 12 sellers (the tethered option 6).

### Prices I could not confirm (do not rely on them)

- Polymaker PolyLite PETG: snippets said $16.99–$22.99; MatterHackers' price field was blank.
- Overture PETG: snippet said $14.99; the page had a bot check.
- Adafruit 12 V 5 A supply #352 ($24.95) and Adafruit 8×AA holder #875 ($5.95) were seen but are **out of stock**.
- SkyRC B6neo+ charger: probably $39.99, from a mis-rendered price on the page.
- Race Day Quads XT60 pigtail.
- Arduino Nano Every on the Arduino store. SparkFun shows $13.70 for DEV-15590, which is confirmed.

## 2. Lewis form factor table (`LEWIS_Y` in `backend/forge/systems/gears.py`)

**Result: all 24 rows match Shigley's Table 14-2 exactly.**

**Source read:** Budynas & Nisbett, *Shigley's Mechanical Engineering Design*, 10th ed., Chapter 14 (free sample chapter from McGraw-Hill):
- PDF: https://highered.mheducation.com/sites/dl/free/9814595284/1054140/Budynas_Chapter_14.pdf
- Table 14-2, book page 730 (PDF page 6). Caption: "Values of the Lewis Form Factor Y (These Values Are for a Normal Pressure Angle of 20°, Full-Depth Teeth, and a Diametral Pitch of Unity in the Plane of Rotation)".
- Page 729 defines Y = πy. The table gives Y, not y = Y/π.
- The text says the equation assumes the greatest force acts at the tooth tip, so these are tip-load values.

| Teeth | gears.py | Shigley T14-2 | | Teeth | gears.py | Shigley T14-2 |
|---|---|---|---|---|---|---|
| 12 | 0.245 | 0.245 ✓ | | 26 | 0.346 | 0.346 ✓ |
| 13 | 0.261 | 0.261 ✓ | | 28 | 0.353 | 0.353 ✓ |
| 14 | 0.277 | 0.277 ✓ | | 30 | 0.359 | 0.359 ✓ |
| 15 | 0.290 | 0.290 ✓ | | 34 | 0.371 | 0.371 ✓ |
| 16 | 0.296 | 0.296 ✓ | | 38 | 0.384 | 0.384 ✓ |
| 17 | 0.303 | 0.303 ✓ | | 43 | 0.397 | 0.397 ✓ |
| 18 | 0.309 | 0.309 ✓ | | 50 | 0.409 | 0.409 ✓ |
| 19 | 0.314 | 0.314 ✓ | | 60 | 0.422 | 0.422 ✓ |
| 20 | 0.322 | 0.322 ✓ | | 75 | 0.435 | 0.435 ✓ |
| 21 | 0.328 | 0.328 ✓ | | 100 | 0.447 | 0.447 ✓ |
| 22 | 0.331 | 0.331 ✓ | | 150 | 0.460 | 0.460 ✓ |
| 24 | 0.337 | 0.337 ✓ | | 300 | 0.472 | 0.472 ✓ |

- **Rows that differ:** none.
- **Rows the source lists that gears.py does not:** 400 → 0.480 and rack → 0.485. gears.py returns `None` above 300 teeth.
- **Rows in gears.py that the source does not list:** none.

**A second, older table that disagrees slightly.** RoyMech (https://roymech.org/Useful_Tables/Drive/Gears.html, column "Load Near Tip of Teeth, 20 deg FD") and Martin Sprocket & Gear's Gear Engineering Data, p. G-84, Table Two, print identical values to each other, so they count as one source. They are 0.000–0.003 lower than Shigley in most rows:
- Largest gap: 13 teeth, 0.264 versus Shigley's 0.261 (here the older table is higher).
- Other examples: 16 → 0.295 and 20 → 0.320.

So they do not independently confirm Shigley's numbers, and the gaps are small (0.003 in 0.261, about 1.1%). That could only change a result sitting right at a limit; the lowest tooth safety factor in the examples is 2.1 at twice the motor's holding torque, where 2 is asked (4.2 before that load factor was added on Dec 14). With 1.1% less it would be 2.10: still above 2. The citation in gears.py should name Shigley 10th ed., Table 14-2, p. 730.

**Caveat.** An AI research subagent extracted the text of the McGraw-Hill sample chapter and reported the values above. Nobody has compared them with the PDF by eye.
