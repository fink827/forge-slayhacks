"""A real model answer, kept so that a visitor without a key can try the confirm form and the build.

It is a recording, and the app says so: Gemini 3.5 Flash-Lite's one answer to picture t20 of the held-out
set (script-drawn), copied unchanged from docs/evidence/sketch/test/gemini/t20.json; a test compares them.
The picture is frontend/public/sketch-example.jpg. Only the reading is recorded: it goes through
sketch.interpret like any other, and the build is live."""

RECORDED = "2026-12-06"
READ_BY = {'provider': 'gemini', 'label': 'Google Gemini', 'model': 'gemini-3.5-flash-lite'}
READING = {'kind': 'flange',
 'reason': 'The drawing shows a flat round disc with a center hole and a ring of three bolt holes.',
 'unit_written': 'mm',
 'dimensions': [{'name': 'diameter', 'value': 68.0, 'written': 'Ø68', 'source': 'read'},
                {'name': 'thickness', 'value': 9.0, 'written': '9', 'source': 'read'},
                {'name': 'center_hole_diameter', 'value': 17.0, 'written': 'Ø17', 'source': 'read'},
                {'name': 'bolt_holes', 'value': 3.0, 'written': '3x', 'source': 'read'},
                {'name': 'bolt_hole_diameter', 'value': 6.0, 'written': 'Ø6', 'source': 'read'},
                {'name': 'bolt_circle_diameter', 'value': 48.0, 'written': '', 'source': 'assumed'}],
 'unreadable': [],
 'not_included': ['side']}
