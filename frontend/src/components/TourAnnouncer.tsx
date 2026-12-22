"use client";
import { useForge } from "@/lib/store";

/** The guided demo, for screen readers, on every page. It sits in the root layout, so it is not remounted when
 *  the demo moves between the Parts and Systems pages: each step and each result is announced once, as it
 *  changes (the running timer is not). The demo is stopped with its Stop button. */
export default function TourAnnouncer() {
  const tour = useForge((s) => s.tour);
  return (
    <div role="status" aria-live="polite" aria-atomic="true" className="sr-only" data-testid="tour-status">
      {tour ? `${tour.closing ? "Demo done." : `Demo step ${tour.step} of ${tour.total}.`} ${tour.caption}` : ""}
    </div>
  );
}
