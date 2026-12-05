const $ = s => document.querySelector(s);
const audio = $("#audio");
let LIB = [], INBOX = [], playlist = [], pIndex = -1, curId = null;
let recent = [];
try { recent = JSON.parse(localStorage.getItem("music.recent") || "[]"); } catch(e){ recent = []; }

const fmt = s => { s = Math.max(0, s|0); return Math.floor(s/60) + ":" + String(s%60).padStart(2,"0"); };
const cover = c => c || "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="300"><rect width="300" height="300" fill="#282828"/><text x="150" y="185" font-size="120" fill="#555" text-anchor="middle">♫</text></svg>');

async function api(path, body){
  const opt = body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {};
  return (await fetch(path, opt)).json();
}

/* ---------- Tabs ---------- */
function setTab(name){
  document.querySelectorAll(".nav-item,.mnav").forEach(b => b.classList.toggle("active", b.dataset.tab===name));
  document.querySelectorAll(".tabpane").forEach(p => p.classList.toggle("active", p.id==="tab-"+name));
  if(name==="home") renderHome();
  if(name==="library") renderLibrary();
  if(name==="inbox") loadInbox();
}
document.querySelectorAll("[data-tab]").forEach(b => b.onclick = () => setTab(b.dataset.tab));

/* ---------- Greeting ---------- */
function greet(){
  const h = new Date().getHours();
  return h<6?"Доброй ночи":h<12?"Доброе утро":h<18?"Добрый день":"Добрый вечер";
}

/* ---------- Albums ---------- */
function albumsOf(list){
  const m = new Map();
  for(const t of list){
    const key = (t.album || t.artist || "Синглы");
    if(!m.has(key)) m.set(key, {name:key, artist:t.artist||"", cover:t.cover, tracks:[]});
    m.get(key).tracks.push(t);
  }
  return [...m.values()];
}

/* ---------- Rows ---------- */
function trackRow(t, kind){
  const sub = [t.artist, t.album].filter(Boolean).join(" · ") || "—";
  let acts = `<span class="rdur">${fmt(t.duration)}</span>`;
  if(kind==="search") acts += `<button class="chip primary" data-act="dl" data-id="${t.id}">Скачать</button>`;
  if(kind==="inbox") acts = `<button class="chip primary" data-act="keep" data-id="${t.id}">Сохранить</button><button class="chip del" data-act="del" data-id="${t.id}">Удалить</button>`;
  return `<div class="row" data-id="${t.id}" data-kind="${kind}">
    <img class="art" src="${cover(t.cover||t.thumbnail)}" alt="">
    <div class="rm"><div class="rt">${t.title||""}</div><div class="rs">${sub}</div></div>
    <div class="racts">${acts}</div></div>`;
}

function renderRows(el, items, kind){
  if(!items.length){ el.innerHTML = '<div class="empty">Пусто</div>'; return; }
  el.innerHTML = items.map(t => trackRow(t, kind)).join("");
  el.querySelectorAll(".row").forEach(r => {
    r.onclick = e => {
      if(e.target.dataset.act) return;
      const kind = r.dataset.kind;
      const list = kind==="search" ? window.__search : (kind==="inbox" ? INBOX : LIB);
      playList(list, list.findIndex(x=>x.id===r.dataset.id));
    };
  });
  el.querySelectorAll("[data-act]").forEach(b => b.onclick = e => {
    e.stopPropagation();
    const id=b.dataset.id, act=b.dataset.act;
    if(act==="dl") download(id,b);
    if(act==="keep") keep(id);
    if(act==="del") del(id);
  });
}

/* ---------- Home ---------- */
function renderHome(){
  $("#greet").textContent = greet();
  const rec = recent.map(id => LIB.find(t=>t.id===id)).filter(Boolean);
  $("#recentTitle").hidden = !rec.length;
  renderRows($("#recent"), rec.slice(0,6), "library");
  const al = albumsOf(LIB);
  $("#albumGrid").innerHTML = al.length ? al.map(a => `
    <div class="card" data-album="${a.name.replace(/"/g,'&quot;')}">
      <img class="art" src="${cover(a.cover)}" alt="">
      <div class="ct">${a.name}</div><div class="cs">${a.artist||""} · ${a.tracks.length} тр.</div>
      <button class="play-fab" data-fab="${a.name.replace(/"/g,'&quot;')}">▶</button>
    </div>`).join("") : '<div class="empty">Медиатека пуста. Скачай что-нибудь во вкладке Поиск.</div>';
  $("#albumGrid").querySelectorAll(".card").forEach(c => c.onclick = () => openAlbum(c.dataset.album));
}

function openAlbum(name){
  const a = albumsOf(LIB).find(x=>x.name===name);
  if(!a) return;
  setTab("library");
  $("#libTitle").textContent = name;
  renderRows($("#libraryBody"), a.tracks, "library");
  const back = document.createElement("button");
  back.className = "chip ghost"; back.textContent = "← Назад";
  back.style.marginBottom = "12px";
  back.onclick = renderLibrary;
  $("#libraryBody").prepend(back);
}

/* ---------- Library ---------- */
function renderLibrary(){
  $("#libTitle").textContent = "Медиатека";
  const al = albumsOf(LIB);
  $("#libraryBody").innerHTML = al.length ? `<div class="grid">${al.map(a=>`
    <div class="card" data-album="${a.name.replace(/"/g,'&quot;')}">
      <img class="art" src="${cover(a.cover)}" alt="">
      <div class="ct">${a.name}</div><div class="cs">${a.artist||""} · ${a.tracks.length} тр.</div>
      <button class="play-fab" data-fab="${a.name.replace(/"/g,'&quot;')}">▶</button>
    </div>`).join("")}</div>` : '<div class="empty">Медиатека пуста</div>';
  $("#libraryBody").querySelectorAll(".card").forEach(c => c.onclick = () => openAlbum(c.dataset.album));
}
$("#rescanBtn").onclick = async () => { await api("/api/rescan",{}); await loadLibrary(); renderLibrary(); };

/* ---------- Inbox ---------- */
async function loadInbox(){
  const r = await api("/api/inbox"); INBOX = r.tracks||[];
  renderRows($("#inboxList"), INBOX, "inbox");
  const n = INBOX.length;
  $("#inboxBadge").textContent = n||""; $("#inboxBadge").style.display = n?"":"none";
}
$("#rescanInbox").onclick = loadInbox;

/* ---------- Search ---------- */
let st;
$("#q").addEventListener("input", () => { clearTimeout(st); st = setTimeout(doSearch, 400); });
async function doSearch(){
  const q = $("#q").value.trim();
  if(!q){ setTab("home"); return; }
  if(!$("#tab-search").classList.contains("active")) setTab("search");
  $("#searchResults").innerHTML = '<div class="empty">Ищу…</div>';
  const r = await api("/api/search?q="+encodeURIComponent(q));
  window.__search = r.results||[];
  renderRows($("#searchResults"), window.__search, "search");
}

/* ---------- Actions ---------- */
async function download(id, btn){
  const t = (window.__search||[]).find(x=>String(x.id)===String(id));
  if(!t) return;
  btn.disabled=true; const old=btn.textContent; btn.textContent="…";
  const r = await api("/api/download",{url:t.url});
  btn.disabled=false; btn.textContent=old;
  if(r.ok){ await loadInbox(); setTab("inbox"); }
  else alert("Не скачалось: "+(r.error||"источник недоступен"));
}
async function keep(id){ await api("/api/keep",{id}); await loadInbox(); await loadLibrary(); }
async function del(id){ if(!confirm("Удалить файл?"))return; await api("/api/delete",{id}); await loadInbox(); }

/* ---------- Player ---------- */
function playList(list, i){
  if(i<0||!list.length) return;
  playlist = list; playIndex(i);
}
function playById(id){
  const list = LIB.concat(INBOX), i = list.findIndex(x=>x.id===id);
  if(i>=0) playList(list, i);
}
function playIndex(i){
  if(i<0||i>=playlist.length) return;
  pIndex=i; const t=playlist[i]; curId=t.id;
  audio.src="/media/"+t.id;
  $("#pCover").src=cover(t.cover);
  $("#pTitle").textContent=t.title||"—";
  $("#pArtist").textContent=[t.artist,t.album].filter(Boolean).join(" · ");
  $("#pPlay").textContent="⏸";
  audio.play().catch(()=>$("#pPlay").textContent="▶");
  recent=[t.id,...recent.filter(x=>x!==t.id)].slice(0,20);
  localStorage.setItem("music.recent",JSON.stringify(recent));
  highlight();
  if("mediaSession" in navigator){
    navigator.mediaSession.metadata=new MediaMetadata({title:t.title||"",artist:t.artist||"",album:t.album||"",artwork:t.cover?[{src:t.cover}]:[]});
  }
}
function highlight(){
  document.querySelectorAll(".row").forEach(r=>r.classList.toggle("playing", r.dataset.id===curId));
}
$("#pPlay").onclick=()=>audio.paused?audio.play():audio.pause();
$("#pPrev").onclick=()=>playIndex(pIndex-1);
$("#pNext").onclick=()=>playIndex(pIndex+1);
$("#pQueue").onclick=()=>{ setTab("library"); };
audio.onended=()=>playIndex(pIndex+1);
audio.onplay=()=>{$("#pPlay").textContent="⏸";highlight();};
audio.onpause=()=>$("#pPlay").textContent="▶";
audio.ontimeupdate=()=>{
  const d=audio.duration||0;
  $("#pSeek").value=d?audio.currentTime/d*1000:0;
  $("#pTime").textContent=fmt(audio.currentTime);
  $("#pDur").textContent=fmt(d);
};
$("#pSeek").oninput=e=>{ if(audio.duration) audio.currentTime=audio.duration*(e.target.value/1000); };
$("#pVol").oninput=e=>audio.volume=e.target.value/100;

if("mediaSession" in navigator){
  navigator.mediaSession.setActionHandler("play",()=>audio.play());
  navigator.mediaSession.setActionHandler("pause",()=>audio.pause());
  navigator.mediaSession.setActionHandler("previoustrack",()=>playIndex(pIndex-1));
  navigator.mediaSession.setActionHandler("nexttrack",()=>playIndex(pIndex+1));
}

/* ---------- Init ---------- */
async function loadLibrary(){ const r=await api("/api/library"); LIB=r.tracks||[]; }
(async()=>{
  await loadLibrary(); await loadInbox(); renderHome();
  if("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(()=>{});
})();