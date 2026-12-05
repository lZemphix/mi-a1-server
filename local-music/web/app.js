const $ = s => document.querySelector(s);
const audio = $("#audio");
let LIB = [], INBOX = [], playlist = [], pIndex = -1, curId = null;

const fmt = s => { s = Math.max(0, s|0); return Math.floor(s/60) + ":" + String(s%60).padStart(2,"0"); };
const cover = c => c || "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="46" height="46"><rect width="46" height="46" fill="#1f1f27"/><text x="23" y="30" font-size="20" fill="#8a8a99" text-anchor="middle">♫</text></svg>');

async function api(path, body){
  const opt = body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {};
  const r = await fetch(path, opt); return r.json();
}

function setTab(name){
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.dataset.tab===name));
  document.querySelectorAll(".tabpane").forEach(p => p.classList.toggle("active", p.id==="tab-"+name));
  if(name==="library") loadLibrary();
  if(name==="inbox") loadInbox();
}
document.querySelectorAll(".tab").forEach(t => t.onclick = () => setTab(t.dataset.tab));

function itemHTML(t, kind){
  const dur = t.duration ? " · " + fmt(t.duration) : "";
  let acts = "";
  if(kind==="search") acts = `<button class="btn primary" data-act="dl" data-id="${t.id}">Скачать</button>`;
  if(kind==="library" || kind==="inbox"){
    acts = `<button class="btn ok" data-act="play" data-id="${t.id}">▶</button>`;
    if(kind==="inbox") acts += `<button class="btn ok" data-act="keep" data-id="${t.id}">Сохранить</button><button class="btn del" data-act="del" data-id="${t.id}">Удалить</button>`;
  }
  const sub = kind==="search" ? (t.uploader||"") + dur : (t.artist||"—") + dur;
  return `<div class="item" data-id="${t.id}">
    <img class="cover" src="${cover(t.cover||t.thumbnail)}" alt="">
    <div class="info"><div class="t">${t.title||""}</div><div class="s">${sub}</div></div>
    <div class="acts">${acts}</div></div>`;
}

function renderInto(el, items, kind){
  if(!items.length){ el.innerHTML = '<div class="empty">Пусто</div>'; return; }
  el.innerHTML = items.map(t => itemHTML(t, kind)).join("");
}

// Поиск
let searchTimer;
$("#q").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(doSearch, 400); });
$("#searchBtn").onclick = doSearch;
async function doSearch(){
  const q = $("#q").value.trim();
  if(!q){ $("#searchResults").innerHTML = '<div class="empty">Введите запрос</div>'; return; }
  $("#searchResults").innerHTML = '<div class="empty">Ищу…</div>';
  const r = await api("/api/search?q=" + encodeURIComponent(q));
  renderInto($("#searchResults"), r.results||[], "search");
  bindActions($("#searchResults"));
}

// Медиатека / Inbox
async function loadLibrary(){
  const r = await api("/api/library"); LIB = r.tracks||[];
  renderInto($("#libraryList"), LIB, "library"); bindActions($("#libraryList"));
}
async function loadInbox(){
  const r = await api("/api/inbox"); INBOX = r.tracks||[];
  renderInto($("#inboxList"), INBOX, "inbox"); bindActions($("#inboxList"));
  $("#inboxCount").textContent = INBOX.length || "";
  $("#inboxCount").style.display = INBOX.length ? "" : "none";
}
$("#rescanBtn").onclick = async () => { await api("/api/rescan", {}); loadLibrary(); };
$("#rescanInbox").onclick = loadInbox;

function bindActions(root){
  root.querySelectorAll("[data-act]").forEach(b => b.onclick = () => {
    const act = b.dataset.act, id = b.dataset.id;
    if(act==="dl") download(id, b);
    if(act==="play") playById(id);
    if(act==="keep") keep(id);
    if(act==="del") del(id);
  });
}

async function download(id, btn){
  const t = (window.__search||[]).find(x => String(x.id)===String(id));
  if(!t) return;
  btn.disabled = true; btn.textContent = "…";
  const r = await api("/api/download", {url: t.url});
  btn.disabled = false; btn.textContent = "Скачать";
  if(r.ok){ await loadInbox(); setTab("inbox"); }
  else alert("Ошибка: " + (r.error||"не скачано"));
}

async function keep(id){
  await api("/api/keep", {id}); await loadInbox(); await loadLibrary();
}
async function del(id){
  if(!confirm("Удалить файл?")) return;
  await api("/api/delete", {id}); await loadInbox();
}

// Плеер
function playById(id){
  let list = LIB.concat(INBOX), t = list.find(x => x.id===id);
  if(!t) return;
  playlist = list; pIndex = list.indexOf(t); playIndex(pIndex);
}
function playIndex(i){
  if(i<0 || i>=playlist.length) return;
  pIndex = i; const t = playlist[i]; curId = t.id;
  audio.src = "/media/" + t.id;
  $("#pCover").src = cover(t.cover);
  $("#pTitle").textContent = t.title || "—";
  $("#pArtist").textContent = t.artist || "";
  $("#player").classList.remove("hidden");
  $("#pPlay").textContent = "⏸";
  audio.play().catch(()=>{ $("#pPlay").textContent = "▶"; });
  if("mediaSession" in navigator){
    navigator.mediaSession.metadata = new MediaMetadata({title: t.title||"", artist: t.artist||"", album: t.album||"", artwork: t.cover?[{src:t.cover}]:[]});
  }
}
$("#pPlay").onclick = () => { if(audio.paused) audio.play(); else audio.pause(); };
$("#pPrev").onclick = () => playIndex(pIndex-1);
$("#pNext").onclick = () => playIndex(pIndex+1);
$("#pClose").onclick = () => { audio.pause(); $("#player").classList.add("hidden"); };
audio.onended = () => playIndex(pIndex+1);
audio.onplay = () => $("#pPlay").textContent = "⏸";
audio.onpause = () => $("#pPlay").textContent = "▶";
audio.ontimeupdate = () => {
  const d = audio.duration||0;
  $("#pSeek").value = d ? (audio.currentTime/d*1000) : 0;
  $("#pTime").textContent = fmt(audio.currentTime) + " / " + fmt(d);
};
$("#pSeek").oninput = e => { if(audio.duration) audio.currentTime = audio.duration * (e.target.value/1000); };
$("#pVol").oninput = e => audio.volume = e.target.value/100;

if("mediaSession" in navigator){
  navigator.mediaSession.setActionHandler("play", ()=>audio.play());
  navigator.mediaSession.setActionHandler("pause", ()=>audio.pause());
  navigator.mediaSession.setActionHandler("previoustrack", ()=>playIndex(pIndex-1));
  navigator.mediaSession.setActionHandler("nexttrack", ()=>playIndex(pIndex+1));
}

// override search render to keep results for download
const _renderInto = renderInto;
renderInto = function(el, items, kind){
  if(kind==="search") window.__search = items;
  _renderInto(el, items, kind);
};

loadLibrary(); loadInbox();
if("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(()=>{});