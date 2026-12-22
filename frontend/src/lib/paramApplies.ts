// Which of a Custom part's values mean something for its base shape, for the single-part page: a box has no
// diameter (the cylinder and tube fields), a cylinder has no length or width. Only the plain primitive bases
// hide anything; revolve, loft and sweep take their size from a feature, so every value stays listed for them.
// Values of other templates are never hidden. Systems does NOT use this: there a link or a feature expression
// may read a value the part's own geometry ignores, so the Part tab lists every value (SystemsWorkspace.tsx).
const BY_BASE: Record<string, readonly string[]> = {
  box: ["length", "width", "height"],
  cylinder: ["diameter", "height"],
  tube: ["diameter", "inner_diameter", "height"],
};
const BASE_FIELDS = ["length", "width", "height", "diameter", "inner_diameter"];

export function paramApplies(template: string | undefined, params: Record<string, unknown> | undefined, name: string, base0 = "box"): boolean {
  if (template !== "custom" || !BASE_FIELDS.includes(name)) return true;
  const used = BY_BASE[String(params?.base_shape ?? base0)];
  return !used || used.includes(name);
}
