/**
 * Прокси к Telegram Bot API для Vercel.
 *
 * Зачем: домен workers.dev в РФ блокируется по SNI (соединение висит),
 * а vercel.app открывается. Работает как Cloudflare-воркер: любой путь
 * /bot<token>/<method> переписывается на api.telegram.org.
 *
 * Деплой: `vercel --prod` из каталога notify-bot, затем worker_url
 * в /opt/notify-bot/config.json заменить на выданный адрес.
 */
const USER_AGENT =
  "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36";

async function readBody(req) {
  if (req.body && typeof req.body === "object" && !Buffer.isBuffer(req.body)) {
    return JSON.stringify(req.body);
  }
  if (typeof req.body === "string") return req.body;
  if (Buffer.isBuffer(req.body)) return req.body;
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  return chunks.length ? Buffer.concat(chunks) : undefined;
}

module.exports = async function handler(req, res) {
  const query = req.query || {};
  const path = query.path;
  if (!path) {
    res.status(404).json({ ok: false, error: "no path" });
    return;
  }

  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (key === "path") continue;
    if (Array.isArray(value)) value.forEach((item) => search.append(key, item));
    else if (value != null) search.append(key, String(value));
  }

  const target =
    "https://api.telegram.org/" + path + (search.toString() ? "?" + search.toString() : "");

  const headers = { "user-agent": USER_AGENT };
  if (req.headers["content-type"]) headers["content-type"] = req.headers["content-type"];

  let body;
  if (req.method !== "GET" && req.method !== "HEAD") {
    body = await readBody(req);
  }

  try {
    const upstream = await fetch(target, {
      method: req.method,
      headers,
      body,
      redirect: "manual",
    });
    res.status(upstream.status);
    const type = upstream.headers.get("content-type");
    if (type) res.setHeader("content-type", type);
    res.send(Buffer.from(await upstream.arrayBuffer()));
  } catch (error) {
    res.status(502).json({ ok: false, error: String(error) });
  }
};
