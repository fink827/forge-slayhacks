/** What each check is about, in everyday words. Display only: the server's id and title stay as they are, and the title is
 *  shown under the check's Details. A check not listed here has a title that reads plainly as it is. */
const PLAIN: Record<string, string> = {
  mates: "Parts joined as designed",
  interference: "Parts overlapping",
  motion: "Parts hitting while it moves",
  fasteners: "Screws",
  drive: "Motor strong enough",
  grip: "How hard it grips",
  teeth: "Gear tooth strength",
  mesh: "Gear teeth fitting together",
  jaw: "How wide the jaws open",
  travel: "Room to move",
  retention: "Parts staying on their shafts",
  stability: "Tipping over",
  ground: "Standing on the ground",
  flat_torque: "Parts turning with their shaft",
  motor_shaft_load: "Load on the motor’s shaft",
  arm_hold: "Motors holding the arm",
  shaft_stress: "Shaft strength",
  bearing_load: "Load on the bearings",
};

export const checkName = (c: { id: string; title: string }) => PLAIN[c.id] ?? c.title;

/** The server's one sentence for a check, with "mates" said as connections; that a gear turns with its shaft is not said as
 *  "carries the torque", because how much torque the flat holds is a check of its own, which can warn beside it. */
export const checkSentence = (c: { id: string; plain?: string | null }) => (c.id === "coupling" ? c.plain?.replace("so the shapes carry the torque.", "so the gears turn with them. How much torque they hold is its own check.")
  : c.id !== "mates" ? c.plain : c.plain
  ?.replace(/^All 1 mates hold\.$/, "The one connection holds.")
  .replace(/^All (\d+) mates hold\.$/, "All $1 connections hold.")
  .replace(/(\d+) of (\d+) mates don't hold\.$/, "$1 of $2 connections do not hold."));
