import type { NextConfig } from "next";

const API = process.env.FORGE_API_URL || "http://127.0.0.1:8000";

// FORGE_DESKTOP=1 builds the downloadable app's frontend: plain static files (`out/`) that the
// backend serves itself on one localhost port, so there is no Next server and no proxy.
// The website build (no flag) is unchanged. desktop/build.py runs it on a copy of this folder:
// an export always builds through `.next`, which would break a dev server running here.
const DESKTOP = process.env.FORGE_DESKTOP === "1";

const nextConfig: NextConfig = DESKTOP
  ? {
      output: "export",
      // every page becomes <route>/index.html, which the backend's static file server finds
      trailingSlash: true,
    }
  : {
      // allows a production build alongside a running dev server (NEXT_DIST_DIR=.next-build)
      distDir: process.env.NEXT_DIST_DIR || ".next",
      poweredByHeader: false,  // no "X-Powered-By: Next.js": don't advertise the framework
      // Pages whose link preview depends on the address are made per request (app/systems): they need the two addresses
      // the build was given, and their tags stand in the page's head for whatever reads them, not only the known crawlers.
      env: { FORGE_API_URL: API, FORGE_PUBLIC_URL: process.env.FORGE_PUBLIC_URL || "http://localhost:3000" },
      htmlLimitedBots: /.*/,
      // no Next.js "N" badge in the corner of the dev server (it showed in screen recordings);
      // error overlays still appear
      devIndicators: false,
      // The browser only ever talks to Next; the CAD/AI backend (and its API keys) stay server-side.
      async rewrites() {
        return [{ source: "/api/:path*", destination: `${API}/api/:path*` }];
      },
      // A Content-Security-Policy on the built website (not on `next dev`, which needs eval).
      // A visitor's own AI key can sit in this origin's localStorage, so limit what a script
      // injection could do: no scripts or connections to other origins, no plugins, no framing
      // by other sites. Inline scripts and styles stay allowed: Next.js's hydration scripts and
      // React's style attributes need them (a nonce would need middleware on every request).
      // Nothing in the app loads from another origin: fonts are self-hosted by next/font, the
      // thumbnails are data: images, and every request goes to /api on this origin.
      async headers() {
        if (process.env.NODE_ENV !== "production") return [];
        const csp = [
          "default-src 'self'",
          "script-src 'self' 'unsafe-inline'",
          "style-src 'self' 'unsafe-inline'",
          "img-src 'self' data: blob:",
          "font-src 'self' data:",
          "connect-src 'self' data: blob:",
          "worker-src 'self' blob:",
          "object-src 'none'",
          "base-uri 'none'",
          "form-action 'self'",
          "frame-ancestors 'self'",
        ].join("; ");
        return [{ source: "/:path*", headers: [{ key: "Content-Security-Policy", value: csp }] }];
      },
      // idle time allowed on a proxied request; a fine verification mesh can be silent for minutes
      experimental: { proxyTimeout: 600_000 },
    };

export default nextConfig;
