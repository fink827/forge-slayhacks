// Helpers shared by the store slices.
import { ApiError } from "../api";

export const LS_KEY = "forge.lastProject";
export const KEY_LS = "forge.anthropicKey"; // only written when the user ticks "remember on this device"
export const KEY_PROVIDER_LS = "forge.keyProvider"; // which provider the remembered key is for (no secret)
export const lsGet = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
export const lsSet = (k: string, v: string | null) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* ignore */ } };

export const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** The visitor asked their system for less motion. */
export const reducedMotion = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function errOf(e: unknown) {
  if (e instanceof ApiError) return { message: e.message, errors: e.errors };
  return { message: e instanceof Error ? e.message : String(e), errors: [] };
}
