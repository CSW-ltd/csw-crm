FROM node:22-alpine AS build
WORKDIR /app
COPY package.json yarn.lock ./
RUN yarn install --frozen-lockfile
COPY . .
# «Yangi versiya» paneli: ilova o'z versiyasini /api/v1/health dagi bilan solishtiradi
ARG APP_VERSION=dev
ENV VITE_APP_VERSION=${APP_VERSION}
RUN yarn build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
