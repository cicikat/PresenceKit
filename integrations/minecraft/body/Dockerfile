FROM node:22-bookworm-slim
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts && mkdir /auth && chown node:node /auth
COPY expedition.mjs cooperation.mjs autonomy.mjs follow.mjs controller.mjs server.mjs collect.mjs build.mjs survival.mjs water.mjs scene.mjs household.mjs ./
USER node
EXPOSE 3210
HEALTHCHECK --interval=15s --timeout=3s CMD node -e "fetch('http://127.0.0.1:3210/health').then(r=>{if(!r.ok)process.exit(1)}).catch(()=>process.exit(1))"
CMD ["node", "server.mjs"]
