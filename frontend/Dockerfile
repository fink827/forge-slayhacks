FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Rewrites are resolved at build time: point /api/* at the backend service.
ARG FORGE_API_URL=http://backend:8000
# The site's public address: link-preview cards (Open Graph) need absolute addresses.
ARG FORGE_PUBLIC_URL=http://localhost:3000
ENV FORGE_API_URL=$FORGE_API_URL FORGE_PUBLIC_URL=$FORGE_PUBLIC_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build /app ./
# Run as the image's unprivileged `node` user. Sources and node_modules stay root-owned
# (read-only to it); `.next` must be writable: Next.js keeps its caches there, including the
# prerender cache of share pages under .next/server.
RUN chown -R node:node .next
USER node
EXPOSE 3000
CMD ["npm", "start"]
