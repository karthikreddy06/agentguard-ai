FROM node:24-alpine@sha256:c20202e30389495313c0525dea9595a486ff2b09dda6bdf40bf95706e2498a54 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY tsconfig.json vite.config.ts playwright.config.ts index.html ./
COPY src/ src/
COPY tests/dashboard.spec.ts tests/dashboard.spec.ts
RUN npm run build

FROM nginx:stable-alpine-slim@sha256:e9eaa7298465eab06d618c51556fdcf3fb5061f9ff40bd28ee898fbd7ee7f900
RUN apk upgrade --no-cache
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /app/dist/ /srv/dashboard/
USER 101:101
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]
