# FORGE: third-party software and licences

**Binary distribution.** No download or other binary is published from this repository, and no third-party source archives are attached to it. A binary build (the Mac app, for example) is a separate distribution: whoever publishes one must attach the matching source archives for every library below, and the licence texts in `licenses/`.

FORGE's own code is under the MIT licence ([`LICENSE`](LICENSE)). FORGE uses the open-source
software below, each under its own licence. This file lists them, says which ones a download of
FORGE contains, and where their source code is. It is not legal advice.

## What each way of getting FORGE contains

| Way | Contains third-party software? |
|---|---|
| Source code (this repository) | One font file, Libre Franklin's Latin part (SIL Open Font License 1.1, unchanged; [`backend/forge/systems/card_fonts/`](backend/forge/systems/card_fonts/)), which letters the link preview pictures. `pip` and `npm` install the libraries below on your machine. |
| Website | Nothing is distributed to visitors except the compiled web page (the frontend libraries in the second table, inside its JavaScript, and the two fonts). FORGE's own model is not used on the site. |
| FORGE's own model (one GGUF file, kept outside this repository) | Not distributed. The trained model file is not published and not used on the site, because the model missed the bar of its sealed exam. It is a modified version of Qwen3.5 0.8B (Apache-2.0); see "FORGE's own model" below. |
| Docker images (built by you with `docker compose`) | Yes: every backend library below. gmsh and pyamg are installed on x86-64 Linux only (`backend/requirements.txt` skips them elsewhere). Built on your machine, not published by us. |
| **Desktop app (macOS download)** | **Yes: a CPython interpreter and every backend library below, including gmsh (GPL-2.0-or-later) and casadi (LGPL-3.0-or-later)**, plus the compiled web page. |

## Backend (Python)

| Library | Version (pinned in `backend/requirements.txt`, or as built) | Licence | Source |
|---|---|---|---|
| CadQuery | 2.8.0 | Apache-2.0 | <https://github.com/CadQuery/cadquery> |
| OCP (cadquery-ocp) with OpenCascade Technology 7.9 | 7.9.3.1.1 | OCP: Apache-2.0; OCCT: LGPL-2.1 with the OCCT exception | <https://github.com/CadQuery/OCP>, <https://dev.opencascade.org> |
| **gmsh** | 4.15.2 | **GPL-2.0-or-later** | <https://gmsh.info/src/gmsh-4.15.2-source.tgz> (and see the last section) |
| casadi (loaded by CadQuery) | 3.8.2 | LGPL-3.0-or-later | <https://github.com/casadi/casadi/releases/tag/3.8.2> |
| scikit-fem | 12.0.2 | BSD-3-Clause | <https://github.com/kinnala/scikit-fem> |
| pyamg | 5.4.1 | MIT | <https://github.com/pyamg/pyamg> |
| scikit-image | 0.26.0 | BSD-3-Clause | <https://github.com/scikit-image/scikit-image> |
| NumPy, SciPy | as installed | BSD-3-Clause | <https://numpy.org>, <https://scipy.org> |
| FastAPI | 0.162.0 | MIT | <https://github.com/fastapi/fastapi> |
| Uvicorn | as installed | BSD-3-Clause | <https://github.com/encode/uvicorn> |
| Pydantic | as installed | MIT | <https://github.com/pydantic/pydantic> |
| Anthropic Python SDK | 2.6.0 | MIT | <https://github.com/anthropics/anthropic-sdk-python> |
| ReportLab | as installed | BSD-3-Clause | <https://www.reportlab.com> |
| pypdfium2 with PDFium | as installed | pypdfium2: Apache-2.0 / BSD-3-Clause; PDFium: BSD-3-Clause and Apache-2.0, with its own third-party notices (in the package's `licenses` folder) | <https://github.com/pypdfium2-team/pypdfium2>, <https://pdfium.googlesource.com/pdfium> |
| Pillow | as installed | MIT-CMU (HPND) | <https://github.com/python-pillow/Pillow> |
| CPython (desktop app), built by python-build-standalone | 3.12 | PSF licence (python-build-standalone: MPL-2.0 for its build scripts) | <https://github.com/astral-sh/python-build-standalone> |

Test-only, not in any download: pytest (MIT). `httpx` and `httpx2` are imported by application code (`backend/forge/outbound.py`, `backend/forge/llm_compat.py`), so a build ships them: httpx is BSD-3-Clause; the licence of httpx2 has not been confirmed.

## Frontend (JavaScript), compiled into the web page

| Library | Licence |
|---|---|
| Next.js, React, React DOM | MIT |
| three.js, React Three Fiber, drei | MIT |
| Zustand, clsx | MIT |
| lucide-react (icons) | ISC |
| Tailwind CSS | MIT |
| Libre Franklin and Source Code Pro fonts (served through `next/font`) | SIL Open Font License 1.1 |

Development tools (TypeScript, ESLint, Playwright) are not part of the page.

## FORGE's own model

The trained model file is not distributed, and the site does not use it: the model missed the bar of its sealed exam
([`docs/evidence/ownmodel/TRAINING.md`](docs/evidence/ownmodel/TRAINING.md)). What follows records what it is made of.

| What | Version | Licence | Source |
|---|---|---|---|
| Qwen3.5 0.8B, the open model it started from | revision `2fc06364715b967f1860aea9cf38778875588b17` | Apache-2.0 | <https://huggingface.co/Qwen/Qwen3.5-0.8B> |
| llama.cpp, the program that runs it | build b12774 | MIT | <https://github.com/ggml-org/llama.cpp> |

**What was changed:** the weights were trained further on FORGE's lessons (LoRA, merged back into the weights) and converted to GGUF with
8-bit numbers. The result is FORGE's and not the Qwen team's, who have not reviewed it. Whoever passes the file on has to include the
Apache-2.0 licence text and this note about the change.

The lessons were made by FORGE's own code (`backend/forge/ownmodel/`). No other model's output and no outside data set is in the right
answers.

Used for training only, and not part of FORGE or of the model file: PyTorch 2.11.0 (BSD-3-Clause), Transformers 5.27.1, PEFT 0.22.0 and
Accelerate 1.16.0 (Apache-2.0).

The Systems Architect can call a visitor's chosen provider (Gemini, Groq, OpenRouter) with the visitor's own key. Those models are services
under their providers' terms, and nothing of them is in FORGE.

## Deployment

The website's HTTPS proxy is the official Caddy image (`caddy:2.11.7`, Apache-2.0); the backend
image is based on `python:3.12-slim` and the frontend image on `node:22-alpine`.
The site runs without FORGE's own model. With a model switched on, a fourth container runs the llama.cpp project's server image (`ghcr.io/ggml-org/llama.cpp`, MIT).

## Data and dimensions

- GT2 pulley grooves use the community-measured dimensions published with droftarts' parametric
  pulley generator (credited in `backend/forge/templates/pulley.py`).
- ISO thread, nut, bolt, screw and bearing dimensions come from the published standards' tables
  (ISO 68-1, 261, 4017, 4032, 4762, 15; ISO 286 fits).

## Copyleft software in the desktop app, and its source code

The Mac download contains the GPL and LGPL software below, unmodified, as the projects publish
it on PyPI. It comes with no warranty. The licence texts travel with the app in
`FORGE.app/Contents/Resources/licenses/`: [`GPL-2.0.txt`](licenses/GPL-2.0.txt),
[`GPL-3.0.txt`](licenses/GPL-3.0.txt), [`LGPL-2.1.txt`](licenses/LGPL-2.1.txt) and
[`LGPL-3.0.txt`](licenses/LGPL-3.0.txt), unchanged from gnu.org. FORGE's own code is MIT, which is
compatible with the GPL, so the download as a whole can be passed on under the GPL's terms;
FORGE's own files stay MIT.

**Where the source is:** this repository holds FORGE's own source only. No `.dmg` or other program build is published from it, so no
third-party source archives are attached to it. A binary build is a separate distribution: whoever
publishes one must attach the matching source archives for every row below (gmsh 4.15.2 first) and the
licence texts in `licenses/`.

Versions were read from the shipped binaries on 2026-12-06 (`gmsh.option.getString("General.BuildInfo")`,
library file names, version strings).

| Component | Licence | Shipped in | Version |
|---|---|---|---|
| **gmsh** | GPL-2.0-or-later, with the authors' exception for Netgen, METIS, OpenCASCADE and ParaView | `python/lib/libgmsh.4.15.dylib` (one library with the components below built in) | 4.15.2 |
| Built into gmsh's library: OpenCASCADE | LGPL-2.1 with the OCCT exception | the same file | 7.8.1 |
| Built into gmsh's library: Netgen, METIS, ALGLIB, ANN, Eigen, MathEx, Voro++, TinyXML2, bamg, Blossom, HXT and the other `contrib` code | their own licences; contained in gmsh's source archive | the same file | as in gmsh 4.15.2 |
| Built into gmsh's library: PETSc, FLTK, MED, HDF5, CGNS, GMP, libpng, libjpeg | BSD-2 (PETSc), LGPL-2.0 with static-linking exception (FLTK), LGPL-3.0 (MED), BSD-3 (HDF5), zlib (CGNS), LGPL-3.0 / GPL-2.0 (GMP), libpng, IJG | the same file | PETSc 3.17.4, FLTK 1.4.0, MED 4.1.0, HDF5 1.10.5, CGNS 3.4.0, libpng 1.6.37, libjpeg 9d; GMP: version not recorded in the binary, so the version and its matching source archive are unresolved |
| OpenCASCADE (CadQuery's) | LGPL-2.1 with the OCCT exception | `site-packages/OCP/.dylibs/libTK*.7.9.3.dylib` | 7.9.3 |
| LibRaw (with CadQuery's OCP) | LGPL-2.1 or CDDL-1.0 | `site-packages/OCP/.dylibs/libraw.23.dylib` | 0.21.5 |
| casadi | LGPL-3.0-or-later | `site-packages/casadi/` | 3.8.2 |
| Inside casadi: qpOASES, CSparse | LGPL-2.1 | `site-packages/casadi/libcasadi_conic_qpoases*`, `libcasadi_linsol_csparse*` | as in casadi 3.8.2's source (`external_packages/`) |
| Inside casadi: SLEQP | LGPL-3.0 | `site-packages/casadi/libsleqp.1.0.1.dylib` | 1.0.1 |
| Inside casadi: GCC runtime (libgfortran, libquadmath, libgcc_s) | GPL-3.0 with the GCC Runtime Library Exception, which allows shipping them with any program | `site-packages/casadi/` | as built by casadi 3.8.2 |

If a binary build is ever published from this source, the exact source archive for every component that build actually contains
must be attached to that distribution, each from the project's own site and checked against its published checksum where
there is one, with a `SOURCES-SHA256.txt` listing each file, its URL and its SHA-256. The component list and versions above were
read from one earlier macOS build; they are **not** an inventory of any future artifact and have to be read again from its
payload. GMP is **unresolved**: its version is not recorded in that binary, so no source archive can be named for it yet.

## Notes on this public copy

This copy is source only. Still open, from the pre-publication audit: the packages shipped in an actual artifact have
not been inventoried against this file (the licence of `httpx2` was not confirmed); GMP's exact version is not
recorded in the binary. The video production sources are not included (their package declares `UNLICENSED`, and
Remotion's terms and the media rights were not checked). Do not publish a download built from this tree before
these are settled.
