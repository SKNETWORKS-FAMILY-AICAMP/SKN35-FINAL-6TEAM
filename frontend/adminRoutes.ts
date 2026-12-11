import type { Connect, Plugin } from "vite";
import { adminPagePaths } from "./src/company-admin/menu.ts";

const serveAdminHtml: Connect.NextHandleFunction = (req, _res, next) => {
  const url = req.url ?? "/";
  const path = url.split("?", 1)[0];
  if (
    (req.method === "GET" || req.method === "HEAD") &&
    (path === "/admin" || path.startsWith("/admin/"))
  ) {
    req.url = "/admin.html" + url.slice(path.length);
  }
  next();
};

export const adminRoutes: Plugin = {
  name: "buildwise-admin-routes",
  configureServer(server) {
    server.middlewares.use(serveAdminHtml);
  },
  configurePreviewServer(server) {
    server.middlewares.use(serveAdminHtml);
  },
  generateBundle: {
    order: "post",
    handler(_options, bundle) {
      const html = bundle["admin.html"];
      if (html?.type !== "asset") this.error("admin.html 빌드 결과가 없습니다.");
      // 배포 서버에서도 메뉴 URL로 바로 들어갈 수 있게 정적 디렉터리 인덱스를 둔다.
      for (const path of adminPagePaths) {
        this.emitFile({
          type: "asset",
          fileName: path.slice(1) + "/index.html",
          source: html.source,
        });
      }
    },
  },
};
