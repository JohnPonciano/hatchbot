FROM node:22-alpine AS build
WORKDIR /code
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html tsconfig.json vite.config.ts ./
COPY src ./src
COPY public ./public
RUN npm run build && chmod -R a+rX dist

FROM nginx:alpine
# A imagem para com SIGQUIT, que espera toda conexão fechar; /api/events nunca fecha sozinha.
RUN sed -i '1i worker_shutdown_timeout 5s;' /etc/nginx/nginx.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /code/dist /usr/share/nginx/html
