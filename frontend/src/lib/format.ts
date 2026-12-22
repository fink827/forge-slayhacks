/** A size's name inside a sentence: "Across flats / Ø" reads "across flats / Ø", and "D-flat depth" keeps its D. */
export const inSentence = (label: string) => (/^[A-Z][a-z]/.test(label) ? label[0].toLowerCase() + label.slice(1) : label);

/** Round to `n` significant figures, as a number (no exponent for the sizes a load takes). */
export function sig(x: number, n = 2): string {
  if (!Number.isFinite(x) || x === 0) return "0";
  const e = n - 1 - Math.floor(Math.log10(Math.abs(x)));
  if (e < 0) return String(Math.round(x / 10 ** -e) * 10 ** -e);
  return Number(x.toFixed(Math.min(e, 6))).toString();
}

/** A load as "N (≈ kg)" for a sentence: two or three significant figures, tonnes from a tonne up. A figure such as
 *  "16909 N (≈ 1723.7 kg)" claims a precision the linear analysis does not have, and 1.7 tonnes on a 27 g wheel
 *  reads as a tool that does not know what it is looking at. */
export function loadText(n: number, g = 9.81): string {
  const kg = n / g;
  const digits = n >= 100 ? 3 : 2;
  const mass = kg >= 1000 ? `${sig(kg / 1000, 2)} t` : `${sig(kg, kg >= 100 ? 3 : 2)} kg`;
  return `${sig(n, digits)} N (≈ ${mass})`;
}
