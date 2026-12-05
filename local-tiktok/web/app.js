"use strict";

const byId = (id) => document.getElementById(id);
const feed = byId("feed");
const empty = byId("feed-empty");
const muteBtn = byId("mute");
let muted = true;

function el(tag, className) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  return node;
}

function iconPlay() {
  return '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
}

function buildItem(video) {
  const item = el("div", "feed-item");
  const player = document.createElement("video");
  player.src = `/api/video/${video.id}`;
  player.loop = true;
  player.playsInline = true;
  player.muted = muted;
  player.preload = "metadata";
  item.append(player);

  const overlay = el("div", "play-overlay");
  overlay.innerHTML = iconPlay();
  overlay.hidden = true;
  item.append(overlay);

  const toggle = () => {
    if (player.paused) {
      player.play().catch(() => {});
      overlay.hidden = true;
    } else {
      player.pause();
      overlay.hidden = false;
    }
  };
  player.addEventListener("click", toggle);

  const fav = el("button", "fav-btn");
  fav.type = "button";
  fav.dataset.id = video.id;
  fav.setAttribute("aria-label", "В избранное");
  const renderFav = (active) => {
    fav.textContent = active ? "♥" : "♡";
    fav.dataset.active = active ? "true" : "false";
  };
  renderFav(Boolean(video.favorite));
  fav.addEventListener("click", async (event) => {
    event.stopPropagation();
    const response = await fetch(`/api/favorite/${video.id}`, { method: "POST" });
    if (response.ok) {
      const data = await response.json();
      renderFav(Boolean(data.favorite));
    }
  });
  item.append(fav);

  if (video.author) {
    const author = el("div", "feed-author");
    author.textContent = video.author;
    item.append(author);
  }
  if (video.hashtags) {
    const tags = el("div", "feed-tags");
    tags.textContent = video.hashtags.startsWith("#") ? video.hashtags : `#${video.hashtags}`;
    item.append(tags);
  }
  return item;
}

async function load() {
  try {
    const response = await fetch("/api/videos", { signal: AbortSignal.timeout(6000) });
    if (!response.ok) throw new Error("videos");
    const videos = await response.json();
    if (!videos.length) {
      empty.hidden = false;
      return;
    }
    empty.hidden = true;
    feed.replaceChildren(...videos.map(buildItem));
    const first = feed.querySelector("video");
    if (first) first.play().catch(() => {});
  } catch {
    empty.hidden = false;
    empty.textContent = "Не удалось загрузить ленту.";
  }
}

muteBtn.addEventListener("click", () => {
  muted = !muted;
  muteBtn.textContent = muted ? "🔇" : "🔊";
  document.querySelectorAll("video").forEach((v) => { v.muted = muted; });
});

const observer = new IntersectionObserver(
  (entries) => {
    for (const entry of entries) {
      const video = entry.target.querySelector("video");
      if (!video) continue;
      if (entry.isIntersecting && entry.intersectionRatio > 0.6) {
        document.querySelectorAll("video").forEach((v) => { if (v !== video) v.pause(); });
        video.play().catch(() => {});
      } else if (!entry.isIntersecting) {
        video.pause();
      }
    }
  },
  { threshold: [0, 0.6, 1] },
);

new MutationObserver(() => {
  document.querySelectorAll(".feed-item").forEach((item) => observer.observe(item));
}).observe(feed, { childList: true });

load();