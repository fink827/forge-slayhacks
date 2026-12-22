/** The start screen's picture tiles: parts to start from, one click each. A tile sends its request, the same as
 *  typing it into the box; nothing is replayed. Its picture, public/start/<id>.webp, is this app's own 3D view after
 *  exactly that click, saved by scripts/start-tiles.mjs: change a tile here, then run the script again.
 *  The front page shows the first four. */
export interface StartTile {
  id: string; label: string;
  /** Sent to FORGE as a typed request. */
  ask: string;
  /** What the click does, for the picture's alt text and the tooltip. */
  does: string;
}

export const TILE_W = 240, TILE_H = 180;

export const START_TILES: StartTile[] = [
  { id: "phone-stand", label: "Phone stand", ask: "A phone stand", does: "sends the request “A phone stand”" },
  { id: "bracket", label: "Shelf bracket", ask: "A shelf bracket 60 mm wide and 4 mm thick with 5 mm holes",
    does: "sends the request “A shelf bracket 60 mm wide and 4 mm thick with 5 mm holes”" },
  { id: "gear", label: "Gear", ask: "Generate a module 1.5 spur gear with 24 teeth, 8 mm face width and a 5 mm D-shaft bore.",
    does: "sends the request for a module 1.5 spur gear with 24 teeth" },
  { id: "box", label: "Electronics box", ask: "Make an electronics enclosure 100 x 60 x 35 mm with 2 mm walls, M3 screw bosses, a lid and ventilation slots.",
    does: "sends the request for a 100 x 60 x 35 mm enclosure with a lid" },
  { id: "wheel", label: "Wheel", ask: "Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.",
    does: "sends the request for a 65 mm wheel on a 4 mm D-shaft" },
  { id: "hook", label: "Wall hook", ask: "A wall hook", does: "sends the request “A wall hook”" },
];
