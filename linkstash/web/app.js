const $ = s => document.querySelector(s);
const api = (p, b) => fetch(p, b ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)} : {})
  .then(async r => ({code: r.status, body: await r.json().catch(() => ({}))}));
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const hue = s => { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0; return h % 360; };

let LINKS = [];
let EDIT_ID = null;
let EDIT_IMAGE = null;

function showAuth(configured){
  $("#authTitle").textContent = configured ? "Вход" : "Создать пароль";
  $("#authNote").textContent = configured ? "Введите пароль доступа." : "Придумайте пароль (от 4 символов).";
  $("#authSubmit").textContent = configured ? "Войти" : "Сохранить";
  $("#authStatus").textContent = "";
  $("#authPassword").value = "";
  $("#authOverlay").hidden = false;
  $("#authPassword").focus();
}

async function enterApp(){
  $("#authOverlay").hidden = true;
  $("#addBtn").hidden = false;
  $("#logout").hidden = false;
  await loadLinks();
}

async function loadLinks(){
  const r = await api("/api/links");
  if(r.code === 401){ showAuth(true); return; }
  LINKS = r.body.links || [];
  render();
}

function render(){
  const grid = $("#grid");
  grid.innerHTML = LINKS.map(card).join("");
  $("#empty").hidden = LINKS.length > 0;
  grid.querySelectorAll("[data-edit]").forEach(b => b.onclick = () => openEdit(+b.dataset.edit));
  grid.querySelectorAll("[data-del]").forEach(b => b.onclick = () => remove(+b.dataset.del));
}

function card(l){
  let host = l.url;
  try { host = new URL(l.url).hostname; } catch(e){}
  const avatar = l.image
    ? `<img src="${esc(l.image)}" alt="">`
    : esc((l.title[0] || "?").toUpperCase());
  const style = l.image ? "" : ` style="background:hsl(${hue(l.title)} 45% 40%)"`;
  return `<div class="card" data-id="${l.id}">
    <a class="card-main" href="${esc(l.url)}" target="_blank" rel="noopener noreferrer">
      <div class="avatar"${style}>${avatar}</div>
      <div class="card-body">
        <div class="card-title">${esc(l.title)}</div>
        <div class="card-host">${esc(host)}</div>
      </div>
    </a>
    <div class="card-actions">
      <button data-edit="${l.id}" title="Изменить">✎</button>
      <button data-del="${l.id}" title="Удалить">✕</button>
    </div>
  </div>`;
}

function openEdit(id){
  EDIT_ID = id || null;
  EDIT_IMAGE = null;
  const link = id ? LINKS.find(l => l.id === id) : null;
  $("#editTitle").textContent = link ? "Изменить ссылку" : "Добавить ссылку";
  $("#fTitle").value = link ? link.title : "";
  $("#fUrl").value = link ? link.url : "";
  $("#fImage").value = "";
  $("#editStatus").textContent = "";
  const preview = $("#fPreview");
  if(link && link.image){ preview.src = link.image; preview.hidden = false; EDIT_IMAGE = link.image; }
  else { preview.removeAttribute("src"); preview.hidden = true; }
  $("#editOverlay").hidden = false;
  $("#fTitle").focus();
}

async function remove(id){
  if(!confirm("Удалить ссылку?")) return;
  await api("/api/delete", {id});
  await loadLinks();
}

$("#authForm").onsubmit = async e => {
  e.preventDefault();
  const password = $("#authPassword").value;
  const configured = $("#authTitle").textContent === "Вход";
  const r = await api(configured ? "/api/login" : "/api/setup", {password});
  if(r.body.ok){ await enterApp(); }
  else { $("#authStatus").textContent = r.body.error || "ошибка"; }
};

$("#logout").onclick = async e => { e.preventDefault(); await api("/api/logout", {}); location.reload(); };
$("#addBtn").onclick = () => openEdit(null);
$("#editCancel").onclick = () => { $("#editOverlay").hidden = true; };

function loadImageFile(file){
  if(!file){ return; }
  if(file.size > 2 * 1024 * 1024){ $("#editStatus").textContent = "картинка больше 2 МБ"; return; }
  const reader = new FileReader();
  reader.onload = () => {
    EDIT_IMAGE = reader.result;
    const preview = $("#fPreview");
    preview.src = reader.result;
    preview.hidden = false;
    $("#editStatus").textContent = "";
  };
  reader.readAsDataURL(file);
}

$("#fImage").onchange = () => loadImageFile($("#fImage").files[0]);

document.addEventListener("paste", e => {
  if ($("#editOverlay").hidden) return;
  const items = (e.clipboardData && e.clipboardData.items) || [];
  for (const item of items){
    if (item.type && item.type.startsWith("image/")){
      const file = item.getAsFile();
      if (file){ loadImageFile(file); e.preventDefault(); }
      break;
    }
  }
});

$("#editForm").onsubmit = async e => {
  e.preventDefault();
  const title = $("#fTitle").value.trim();
  const url = $("#fUrl").value.trim();
  const r = await api("/api/save", {id: EDIT_ID, title, url, image: EDIT_IMAGE});
  if(r.body.ok){ $("#editOverlay").hidden = true; await loadLinks(); }
  else { $("#editStatus").textContent = r.body.error || "ошибка"; }
};

(async () => {
  const me = await api("/api/me");
  if(!me.body.configured){ showAuth(false); return; }
  if(!me.body.authed){ showAuth(true); return; }
  await enterApp();
})();