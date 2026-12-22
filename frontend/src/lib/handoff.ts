// What the front page hands to the page it opens: a machine FORGE's own model has just proposed and FORGE has built, or
// the words for one part. Kept in memory for that one move between pages; never in the address, never stored.
import type { ArchResult } from "./systems";

let machine: { r: ArchResult; request: string } | null = null;
let part: string | null = null;
let request: string | null = null;
let change: string | null = null;

export const giveMachine = (r: ArchResult, request: string) => { machine = { r, request }; };
export const givePart = (words: string) => { part = words; };
/** A sentence that changes the robot base, typed on the front page: the machine page makes the change once the base is on screen. */
export const giveChange = (words: string) => { change = words; };
export const takeChange = () => { const c = change; change = null; return c; };
export const takeMachine = () => { const m = machine; machine = null; return m; };
export const takePart = () => { const p = part; part = null; return p; };
/** A sentence to start from, for the box on the front page. It stays until another takes its place. */
export const giveRequest = (words: string) => { request = words; };
export const givenRequest = () => request;
export const partWaiting = () => part !== null;
export const machineWaiting = () => machine !== null;
