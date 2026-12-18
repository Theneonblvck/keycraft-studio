"use strict";

const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");
const zlib = require("node:zlib");

const PORT = Number.parseInt(process.env.PORT || "8080", 10);
const HOST = process.env.HOST || "0.0.0.0";
const PUBLIC_DIR = path.resolve(__dirname, "public");

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".json": "application/json; charset=utf-8",
  ".webmanifest": "application/manifest+json; charset=utf-8",
  ".png": "image/png",
  ".ico": "image/x-icon",
  ".txt": "text/plain; charset=utf-8",
};

const COMPRESSIBLE_EXTS = new Set([".html", ".js", ".css", ".svg", ".json", ".webmanifest", ".txt"]);

const SECURITY_HEADERS = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "SAMEORIGIN",
  "Referrer-Policy": "strict-origin-when-cross-origin",
};

function resolveSafeFile(urlPathname) {
  let decoded;
  try {
    decoded = decodeURIComponent(urlPathname);
  } catch {
    return null;
  }
  const clean = decoded.replace(/\\/g, "/");
  if (clean.includes("\0")) return null;

  const relative = clean === "/" ? "index.html" : clean.replace(/^\/+/, "");
  const candidates = [relative];
  if (!path.extname(relative)) {
    candidates.push(`${relative}.html`);
    candidates.push(path.join(relative, "index.html"));
  }

  for (const rel of candidates) {
    const resolved = path.resolve(PUBLIC_DIR, rel);
    if (resolved !== PUBLIC_DIR && !resolved.startsWith(PUBLIC_DIR + path.sep)) {
      return null;
    }
    try {
      const stat = fs.statSync(resolved);
      if (stat.isFile()) return resolved;
    } catch {
      // Try next candidate
    }
  }
  return null;
}

function sendFile(req, res, filePath, statusCode = 200) {
  const ext = path.extname(filePath).toLowerCase();
  const contentType = MIME_TYPES[ext] || "application/octet-stream";
  const raw = fs.readFileSync(filePath);
  const acceptEncoding = String(req.headers["accept-encoding"] || "");
  const shouldGzip = COMPRESSIBLE_EXTS.has(ext) && /\bgzip\b/i.test(acceptEncoding);

  const headers = {
    ...SECURITY_HEADERS,
    "Content-Type": contentType,
    "Cache-Control": ext === ".html" || filePath.endsWith("sw.js")
      ? "no-cache"
      : "public, max-age=3600",
  };

  if (shouldGzip) {
    const body = zlib.gzipSync(raw);
    headers["Content-Encoding"] = "gzip";
    headers["Vary"] = "Accept-Encoding";
    headers["Content-Length"] = String(body.length);
    res.writeHead(statusCode, headers);
    if (req.method === "HEAD") res.end();
    else res.end(body);
  } else {
    headers["Content-Length"] = String(raw.length);
    res.writeHead(statusCode, headers);
    if (req.method === "HEAD") res.end();
    else res.end(raw);
  }
}

const server = http.createServer((req, res) => {
  const method = req.method || "GET";
  if (method !== "GET" && method !== "HEAD") {
    res.writeHead(405, { ...SECURITY_HEADERS, "Content-Type": "text/plain; charset=utf-8" });
    res.end("Method Not Allowed");
    return;
  }

  let parsedUrl;
  try {
    parsedUrl = new URL(req.url || "/", `http://${req.headers.host || "localhost"}`);
  } catch {
    res.writeHead(400, { ...SECURITY_HEADERS, "Content-Type": "text/plain; charset=utf-8" });
    res.end("Bad Request");
    return;
  }

  if (parsedUrl.pathname === "/healthz") {
    const body = JSON.stringify({ status: "ok", service: "keycraft-studio" });
    res.writeHead(200, {
      ...SECURITY_HEADERS,
      "Content-Type": "application/json; charset=utf-8",
      "Content-Length": String(Buffer.byteLength(body)),
      "Cache-Control": "no-store",
    });
    res.end(method === "HEAD" ? undefined : body);
    return;
  }

  const target = resolveSafeFile(parsedUrl.pathname);
  if (target) {
    sendFile(req, res, target, 200);
    return;
  }

  const notFound = path.join(PUBLIC_DIR, "404.html");
  if (fs.existsSync(notFound)) {
    sendFile(req, res, notFound, 404);
  } else {
    res.writeHead(404, { ...SECURITY_HEADERS, "Content-Type": "text/plain; charset=utf-8" });
    res.end("Not Found");
  }
});

server.listen(PORT, HOST, () => {
  process.stdout.write(`KeyCraft Studio server listening on http://${HOST}:${PORT}\n`);
});
