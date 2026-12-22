"use client";
import { useEffect, useRef, useState } from "react";

// The browser's own speech recognition (Web Speech API). Not in TypeScript's DOM types.
interface SpeechResultEvent { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }
interface Recogniser {
  lang: string; continuous: boolean; interimResults: boolean;
  onresult: ((e: SpeechResultEvent) => void) | null; onend: (() => void) | null; onerror: ((e: { error: string }) => void) | null;
  start(): void; stop(): void;
}
function speechRecognition(): (new () => Recogniser) | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: new () => Recogniser; webkitSpeechRecognition?: new () => Recogniser };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

/** Dictation into a text box. The browser turns speech into text; FORGE only ever gets the
 *  text, and nothing is sent until the user presses Enter, so a mis-heard request can be fixed
 *  first. Hidden in browsers without speech recognition. */
export function useDictation(text: string, setText: (t: string) => void) {
  const [supported, setSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rec = useRef<Recogniser | null>(null);
  const base = useRef("");
  useEffect(() => { setSupported(!!speechRecognition()); return () => rec.current?.stop(); }, []);
  const toggle = () => {
    if (listening) { rec.current?.stop(); return; }
    const R = speechRecognition();
    if (!R) return;
    const r = new R();
    r.lang = "en-US"; r.continuous = false; r.interimResults = true;
    base.current = text.trim();
    r.onresult = (e) => {
      let heard = "";
      for (let i = 0; i < e.results.length; i++) heard += e.results[i][0].transcript;
      setText((base.current ? base.current + " " : "") + heard.trim());
    };
    r.onerror = (e) => setError(e.error === "not-allowed" ? "Microphone access was refused." : e.error === "no-speech" ? "Nothing was heard." : `Voice input failed (${e.error}).`);
    r.onend = () => { setListening(false); rec.current = null; };
    rec.current = r;
    setError(null);
    setListening(true);
    try { r.start(); } catch { setListening(false); setError("Voice input couldn't start."); }
  };
  return { supported, listening, error, toggle };
}
