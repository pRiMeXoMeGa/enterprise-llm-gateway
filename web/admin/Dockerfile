# Built from web/admin: docker build web/admin
FROM node:24.24.0-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS build
WORKDIR /src
RUN corepack enable pnpm
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
# The workspace also holds the small tool that makes the API types; pnpm needs its list to install.
COPY tools/api-types/package.json tools/api-types/
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

# The image that runs: nginx and the built pages only, as nginx's own user.
FROM nginx:1.31.11-alpine@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8
# Fixes for the base system often arrive before a new nginx image, so take them at build time.
RUN apk upgrade --no-cache
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /src/dist /usr/share/nginx/html
USER 101
EXPOSE 8080
ENTRYPOINT ["nginx", "-g", "daemon off;"]
