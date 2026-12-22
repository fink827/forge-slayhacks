// A tap on the floor of the 3D view while a base's program is shown: the view says where, the path's controls listen.
export interface FloorPoint { ahead: number; left: number }

/** null: the tap was on the machine itself. */
type Heard = (p: FloorPoint | null) => void;
const heard = new Set<Heard>();

export const onFloor = (cb: Heard) => { heard.add(cb); return () => { heard.delete(cb); }; };
export const floorTapped = (p: FloorPoint | null) => heard.forEach((cb) => cb(p));
