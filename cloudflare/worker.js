/**
 * PRESENÇA+ edge gateway.
 *
 * Cloudflare Worker only serves static assets and proxies dynamic Flask routes.
 * The Flask application and SQLite database must run on a persistent backend.
 */
function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body, null, 2), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
  });
}

async function fetchStaticAsset(request, env) {
  const assetUrl = new URL(request.url);
  // The files in ./static are exposed under the Flask-compatible /static/ prefix.
  assetUrl.pathname = assetUrl.pathname.slice("/static".length);
  const assetRequest = new Request(assetUrl.toString(), request);
  return env.ASSETS.fetch(assetRequest);
}

function getBackendOrigin(rawValue) {
  const backend = new URL(rawValue);
  if (backend.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(backend.hostname)) {
    throw new Error("PRESENCA_BACKEND_URL tem de usar HTTPS.");
  }
  if (backend.pathname !== "/" || backend.search || backend.hash || backend.username || backend.password) {
    throw new Error("PRESENCA_BACKEND_URL deve conter apenas a origem, por exemplo https://backend.exemplo.co.mz.");
  }
  return backend;
}

export default {
  async fetch(request, env) {
    const incomingUrl = new URL(request.url);

    if (request.method === "GET" && incomingUrl.pathname === "/__edge-health") {
      return jsonResponse({ status: "ok", service: "presenca-plus-edge" });
    }

    if (incomingUrl.pathname.startsWith("/static/") && env.ASSETS) {
      try {
        const assetResponse = await fetchStaticAsset(request, env);
        if (assetResponse.status !== 404) return assetResponse;
      } catch (error) {
        console.error("Falha ao servir ficheiro estático:", error);
      }
    }

    if (!env.PRESENCA_BACKEND_URL) {
      return new Response(
        "PRESENÇA+ está publicado no Cloudflare, mas falta configurar o backend Flask. " +
        "Defina o secret PRESENCA_BACKEND_URL com a origem HTTPS do servidor que executa a aplicação.",
        { status: 503, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } }
      );
    }

    let backend;
    try {
      backend = getBackendOrigin(env.PRESENCA_BACKEND_URL);
    } catch (error) {
      return new Response("Configuração do backend inválida: " + error.message, {
        status: 500,
        headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" }
      });
    }

    const targetUrl = new URL(request.url);
    targetUrl.protocol = backend.protocol;
    targetUrl.hostname = backend.hostname;
    targetUrl.port = backend.port;
    targetUrl.username = "";
    targetUrl.password = "";
    targetUrl.hash = "";

    try {
      const forwarded = new Request(targetUrl.toString(), request);
      forwarded.headers.set("X-Forwarded-Host", incomingUrl.host);
      forwarded.headers.set("X-Forwarded-Proto", incomingUrl.protocol.slice(0, -1));
      const clientIp = request.headers.get("CF-Connecting-IP");
      if (clientIp) forwarded.headers.set("X-Forwarded-For", clientIp);
      else forwarded.headers.delete("X-Forwarded-For");

      const upstream = await fetch(forwarded);
      const responseHeaders = new Headers(upstream.headers);
      // Assiduidade e dados pessoais nunca devem ser guardados em cache público.
      responseHeaders.set("Cache-Control", "private, no-store");
      responseHeaders.set("X-Presenca-Edge", "cloudflare");
      return new Response(upstream.body, {
        status: upstream.status,
        statusText: upstream.statusText,
        headers: responseHeaders
      });
    } catch (error) {
      console.error("Falha de ligação ao backend PRESENÇA+:", error);
      return new Response(
        "Não foi possível contactar o servidor PRESENÇA+. Verifique o backend Flask e o secret PRESENCA_BACKEND_URL.",
        { status: 502, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } }
      );
    }
  }
};
