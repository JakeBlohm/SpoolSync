const CACHE_NAME = "spoolsync-v23";

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", () => {
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const request = event.request;

  if (request.method !== "GET") {
    return;
  }

  let url;
  try {
    url = new URL(request.url);
  } catch (e) {
    return;
  }

  const path = url.pathname;

  if (
    path.startsWith("/api/") ||
    path.startsWith("/ws") ||
    path.startsWith("/rtc/")
  ) {
    return;
  }

  if (url.origin !== self.location.origin) {
    return;
  }

  const isCacheable =
    path === "/" ||
    path.endsWith(".html") ||
    path.endsWith(".css") ||
    path.endsWith(".js");

  if (!isCacheable) {
    return;
  }

  event.respondWith(
    (async () => {
      try {
        const response = await fetch(request, { cache: "no-cache" });

        if (response && response.ok) {
          const cache = await caches.open(CACHE_NAME);
          cache.put(request, response.clone());
        }

        return response;
      } catch (e) {
        const cached = await caches.match(request);
        if (cached) {
          return cached;
        }

        return new Response("offline", {
          status: 503,
          statusText: "Service Unavailable",
        });
      }
    })()
  );
});
