export default {
  async fetch(req) {
    const url = new URL(req.url);
    const target = "https://api.telegram.org" + url.pathname + url.search;
    const headers = new Headers(req.headers);
    headers.delete("host");
    headers.set("user-agent", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36");
    return fetch(target, {
      method: req.method,
      headers,
      body: req.method === "GET" || req.method === "HEAD" ? undefined : req.body,
    });
  },
};