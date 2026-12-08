FROM node:24-alpine@sha256:c20202e30389495313c0525dea9595a486ff2b09dda6bdf40bf95706e2498a54 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY tsconfig.json vite.config.ts playwright.config.ts index.html ./
COPY src/ src/
COPY tests/dashboard.spec.ts tests/dashboard.spec.ts
RUN npm run build

FROM nginx:stable-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /app/dist/ /srv/dashboard/
USER 101:101
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]
