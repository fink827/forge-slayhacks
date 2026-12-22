"use client";
import { useEffect, useRef, useState, type ImgHTMLAttributes } from "react";
import thumbs from "@/data/thumbs.json";

const SOFT = thumbs as Record<string, string>;

/** A still picture with a small soft copy of itself behind it until it has arrived: the same size, so nothing moves.
 *  Decoded with the frame that first shows it: these are small, and a late decode leaves a blank where it was scrolled to.
 *  `fit`: how the picture sits in its box (contain, or cover from the top left), so the copy sits the same way. */
export default function Soft({ src, fit = "contain", style, alt = "", ...rest }: ImgHTMLAttributes<HTMLImageElement> & { src: string; fit?: "contain" | "cover" }) {
  const img = useRef<HTMLImageElement>(null);
  const [there, setThere] = useState<string | null>(null);
  useEffect(() => { if (img.current?.complete && img.current.naturalWidth > 0) setThere(src); }, [src]);      // it came before the page could listen
  const soft = there === src ? undefined : SOFT[src];
  return (
    // eslint-disable-next-line @next/next/no-img-element -- made once at the size it is shown, with its size given
    <img ref={img} src={src} alt={alt} decoding="sync" onLoad={() => setThere(src)} data-soft={soft ? "" : undefined}
      style={soft ? { backgroundImage: `url(${soft})`, backgroundRepeat: "no-repeat", backgroundOrigin: "content-box", backgroundClip: "content-box",
        backgroundSize: fit, backgroundPosition: fit === "cover" ? "left top" : "center", ...style } : style} {...rest} />
  );
}
