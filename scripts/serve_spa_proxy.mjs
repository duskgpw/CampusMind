#!/usr/bin/env node
/**
 * CampusMind E2E · 轻量 SPA 静态服务 + /api 反向代理（Node 内置模块，无第三方依赖）。
 *
 * 用途：在无宿主后台进程能力的环境下，以容器方式提供可长期在线的前端页面，
 * 使 IDE 浏览器可访问并对后端做同源 /api 请求（等价于 vite dev 的 proxy 行为）。
 *
 * 用法：
 *   node serve_spa_proxy.mjs --port 5173 --dist /web/dist --api http://campusmind-e2e-api:8000
 *
 * - 静态资源从 --dist 目录读取，未命中且无扩展名时回退 index.html（SPA 路由）
 * - /api 前缀请求原样转发到 --api（支持流式 SSE，逐块管道不缓冲）
 */

import http from 'node:http';
import { createReadStream, existsSync, statSync } from 'node:fs';
import { extname, join, normalize } from 'node:path';
import { URL } from 'node:url';

function parseArgs(argv) {
  const out = { port: 5173, dist: '/web/dist', api: 'http://campusmind-e2e-api:8000' };
  for (let i = 0; i < argv.length; i += 1) {
    const key = argv[i];
    const val = argv[i + 1];
    if (key === '--port') { out.port = Number(val); i += 1; }
    else if (key === '--dist') { out.dist = val; i += 1; }
    else if (key === '--api') { out.api = val; i += 1; }
  }
  return out;
}

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.map': 'application/json; charset=utf-8',
};

const args = parseArgs(process.argv.slice(2));
const apiUrl = new URL(args.api);

function proxy(req, res) {
  const upstream = http.request(
    {
      hostname: apiUrl.hostname,
      port: apiUrl.port || 80,
      path: req.url,
      method: req.method,
      headers: { ...req.headers, host: apiUrl.host },
    },
    (up) => {
      res.writeHead(up.statusCode || 502, up.headers);
      up.pipe(res); // 逐块管道，SSE 不被缓冲
    },
  );
  upstream.on('error', (err) => {
    if (!res.headersSent) {
      res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' });
    }
    res.end(JSON.stringify({ code: 'PROXY_ERROR', message: String(err) }));
  });
  req.pipe(upstream);
}

function serveStatic(req, res) {
  const urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
  let rel = normalize(urlPath).replace(/^(\.\.[/\\])+/, '');
  let filePath = join(args.dist, rel);
  if (urlPath === '/' || (existsSync(filePath) && statSync(filePath).isDirectory())) {
    filePath = join(filePath, 'index.html');
  }
  if (!existsSync(filePath) || !statSync(filePath).isFile()) {
    // SPA 回退：无扩展名路径一律回 index.html
    if (!extname(urlPath)) {
      filePath = join(args.dist, 'index.html');
    }
  }
  if (!existsSync(filePath)) {
    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('404 Not Found');
    return;
  }
  const type = MIME[extname(filePath).toLowerCase()] || 'application/octet-stream';
  res.writeHead(200, { 'Content-Type': type, 'Cache-Control': 'no-cache' });
  createReadStream(filePath).pipe(res);
}

const server = http.createServer((req, res) => {
  if ((req.url || '').startsWith('/api')) {
    proxy(req, res);
    return;
  }
  serveStatic(req, res);
});

server.listen(args.port, '0.0.0.0', () => {
  process.stdout.write(`[web] serving ${args.dist} on :${args.port}, /api -> ${args.api}\n`);
});