import type { Metadata } from "next";
import { Libre_Franklin, Source_Code_Pro } from "next/font/google";
import "./globals.css";
import TourAnnouncer from "@/components/TourAnnouncer";
import Tour from "@/components/tour/Tour";

// Libre Franklin for the interface and Source Code Pro for figures: both descend from the American
// gothics of workshop manuals and tool catalogues, both are under the SIL Open Font License.
// next/font downloads them at build time and serves them from the app itself, so the desktop app
// shows them offline.
const sans = Libre_Franklin({ subsets: ["latin"], variable: "--font-sans" });
const mono = Source_Code_Pro({ subsets: ["latin"], variable: "--font-mono" });

const description = "Change a machine in plain language and build it: real CAD parts that fit and move, measured against what you asked for, with drawings and print files.";

// A link to the site pasted into Devpost, Slack, Discord or Messages shows a title, this text and
// the picture in opengraph-image.png (a real screenshot). Those cards need absolute addresses, so
// the site's own address is given at build time (FORGE_PUBLIC_URL, docker-compose.prod.yml).
export const metadata: Metadata = {
  metadataBase: new URL(process.env.FORGE_PUBLIC_URL || "http://localhost:3000"),
  title: "FORGE — Engineering Design Studio",
  description,
  openGraph: { type: "website", siteName: "FORGE", title: "FORGE — Engineering Design Studio", description },
  twitter: { card: "summary_large_image", title: "FORGE — Engineering Design Studio", description },
};

const RESTORING = `try{if(/^\\/parts\\/?$/.test(location.pathname)&&localStorage.getItem("forge.lastProject"))document.documentElement.classList.add("forge-restoring")}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // suppressHydrationWarning: the script below may add a class to <html> before React hydrates it
    <html lang="en" className="dark" suppressHydrationWarning>
      <head>
        {/* A returning visitor's last design is opened on load (store init). Until it is, the start screen is hidden
            and "Opening your last design…" is shown, so the start screen does not flash and then swap under the cursor.
            init() removes the class once the design is open or it has decided not to open one. */}
        <script dangerouslySetInnerHTML={{ __html: RESTORING }} />
      </head>
      <body className={`${sans.variable} ${mono.variable} font-sans antialiased`}>{children}<TourAnnouncer /><Tour /></body>
    </html>
  );
}
