// 원작과 각색 — HTML·CSS·JavaScript 화면 (F2013). 서버 API 형식은 server/api.py에 정의돼 있다.
// 주소: #/ 첫 화면 · #/novel/<id> 소설 · #/finder 조건으로 찾기 (뒤로 가기가 그대로 동작한다)

const $ = (id) => document.getElementById(id);

// 첫 화면 책장. 제목은 novels.json의 title과 같아야 한다.
const SHELF = [
  ["쥬라기 공원 (소설)", "#1E2742", 216, 54], ["위대한 개츠비", "#6D4C86", 190, 48],
  ["일본 침몰", "#2A2433", 204, 46], ["오만과 편견", "#4E7A63", 222, 52],
  ["채식주의자 (소설)", "#3B4566", 182, 44], ["앵무새 죽이기", "#8A5A2B", 210, 50],
  ["반지의 제왕", "#1E2742", 236, 60], ["나미야 잡화점의 기적", "#C99234", 228, 46],
  ["프랑켄슈타인", "#4A3F5C", 200, 50], ["우리들의 행복한 시간", "#4E7A63", 220, 46],
  ["1984 (소설)", "#A2302A", 188, 48], ["연을 쫓는 아이", "#3B4566", 214, 50],
];
const FIND_EXAMPLES = ["1990년대에 출간된 미국 과학 소설", "2000년 이후 영화화된 일본 소설", "영화화된 한국 소설"];

const state = {
  novels: [],          // [{id, label}]
  item: null,          // 선택한 소설 (NovelDetail)
  tab: "ask",
  chats: loadChats(),  // {소설 id: [{role, content, sources, note}]} — 소설별 대화 기록 (F2009)
  compares: {},        // {소설 id: [CompareResponse]}
  film: {},            // {소설 id: 고른 영화 wiki_title}
  busy: false,
};

// ── 공통 ────────────────────────────────────────────────────────────
function esc(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

function baseTitle(title) {
  return title.replace(/\s*\([^)]*\)$/, "");
}

// 마크다운 → HTML. [근거 3, 5]는 누를 수 있는 번호로 바꾼다. 라이브러리를 못 불러오면 일반 텍스트.
function renderBody(text) {
  const html = window.marked && window.DOMPurify
    ? DOMPurify.sanitize(marked.parse(text ?? ""))
    : `<p style="white-space:pre-wrap">${esc(text)}</p>`;
  return html.replace(/\[근거\s*([\d,\s]+)\]/g, (_, nums) =>
    nums.split(",").map((n) => n.trim()).filter(Boolean)
      .map((n) => `<button type="button" class="cite" data-cite="${n}" aria-label="근거 ${n} 보기">${n}</button>`).join(""));
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  let body = null;
  try { body = await res.json(); } catch { /* 본문 없음 */ }
  if (!res.ok) {
    // 서버는 한국어 안내문만 보낸다 (NF2004)
    throw new Error(typeof body?.detail === "string" ? body.detail : "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.");
  }
  return body;
}
const postJson = (path, data) =>
  api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

function loadChats() {
  try { return JSON.parse(localStorage.getItem("novel-lab-chats") || "{}"); } catch { return {}; }
}
function saveChats() {
  try { localStorage.setItem("novel-lab-chats", JSON.stringify(state.chats)); } catch { /* 저장 불가 환경 */ }
}

function showBanner(text, kind = "error") {
  const banner = $("banner");
  banner.textContent = text || "";
  banner.className = `banner${kind === "info" ? " info" : ""}`;
  banner.hidden = !text;
}

function setBusy(busy) {
  state.busy = busy;
  document.body.classList.toggle("busy", busy);
  document.querySelectorAll("main button, main textarea, main input").forEach((el) => {
    if (!el.closest(".sources")) el.disabled = busy;
  });
}

function titlesText(titles, limit = 3) {
  const shown = titles.slice(0, limit).map((t) => `「${t}」`).join(", ");
  return titles.length > limit ? `${shown} 외 ${titles.length - limit}건` : shown;
}

// 출처 유형 라벨 → 화면에 보일 이름과 색. 예) "위키백과 · 영화" → 영화 (위키백과)
function kindOf(label) {
  if (label.includes("메타데이터")) return { cls: "meta", name: "소설 정보", origin: "목록 데이터" };
  const [origin, role = ""] = label.split("·").map((s) => s.trim());
  const roles = {
    "원작 소설": "novel", "영화": "film", "관련 문서": "related",
    "한국어 출간 정보": "bib", "논문": "paper", "올린 자료": "upload",
  };
  return { cls: roles[role] || "related", name: role || label, origin };
}

// 답변이 실제로 인용한 근거만 보여 준다. 없으면 그 사실을 안내한다. (F2008)
function sourcesHtml(sources) {
  if (!sources || !sources.length) return `<p class="no-cite">이 답변에는 인용된 근거가 없습니다.</p>`;
  const rows = sources.map((s) => {
    const k = kindOf(s.label);
    const link = s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">원문 보기</a>` : "";
    return `<li data-nums="${s.numbers.join(" ")}"><span class="src-nums">${s.numbers.join(", ")}</span>` +
      `<span class="src-title">${esc(s.title)}</span>` +
      `<span class="src-meta"><span class="kind ${k.cls}">${esc(k.name)}</span><span>${esc(k.origin)}</span>${link}</span></li>`;
  }).join("");
  return `<details class="sources"><summary>근거 ${sources.length}건 보기</summary><ol>${rows}</ol></details>`;
}

// 인용 번호를 누르면 그 답변의 근거 목록을 펼치고 해당 근거를 형광펜으로 표시한다.
document.addEventListener("click", (e) => {
  const cite = e.target.closest(".cite");
  if (!cite) return;
  const details = cite.closest(".a, .compare")?.querySelector(".sources");
  if (!details) return;
  details.open = true;
  const row = [...details.querySelectorAll("li")].find((li) => li.dataset.nums.split(" ").includes(cite.dataset.cite));
  if (!row) return;
  row.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  row.classList.remove("flash");
  void row.offsetWidth;
  row.classList.add("flash");
  setTimeout(() => row.classList.remove("flash"), 1600);
});

// ── 화면 전환 (주소 해시) ───────────────────────────────────────────
function go(hash) {
  if (location.hash === hash) route(); else location.hash = hash;
}

async function route() {
  const hash = location.hash || "#/";
  const novelMatch = hash.match(/^#\/novel\/(.+)$/);
  $("finder-btn").setAttribute("aria-current", hash === "#/finder" ? "page" : "false");
  $("home").hidden = !(hash === "#/" || hash === "");
  $("finder").hidden = hash !== "#/finder";
  $("novel").hidden = !novelMatch;
  if (!novelMatch) { document.title = "원작과 각색"; showBanner(""); }
  window.scrollTo(0, 0);
  if (novelMatch) await openNovel(decodeURIComponent(novelMatch[1]));
  if (hash === "#/finder") $("condition").focus();
}

// ── 검색창 (자동완성) ───────────────────────────────────────────────
let activeOption = -1;

function matches(query) {
  const q = query.trim().toLowerCase().replace(/\s+/g, "");
  if (!q) return [];
  const scored = [];
  for (const n of state.novels) {
    const at = n.label.toLowerCase().replace(/\s+/g, "").indexOf(q);
    if (at >= 0) scored.push([at, n]);
  }
  return scored.sort((a, b) => a[0] - b[0]).slice(0, 8).map(([, n]) => n);
}

function renderOptions() {
  const list = $("novel-options");
  const found = matches($("novel-search").value);
  const open = $("novel-search").value.trim() !== "";
  list.hidden = !open;
  $("novel-search").setAttribute("aria-expanded", String(open));
  activeOption = found.length ? 0 : -1;
  list.innerHTML = found.map((n, i) => {
    const m = n.label.match(/^(.*) \((\d{4})\)$/);
    const [title, year] = m ? [m[1], m[2]] : [n.label, ""];
    return `<li role="option" id="opt-${i}" data-id="${esc(n.id)}" aria-selected="${i === 0}">` +
      `<span>${esc(title)}</span><span class="year">${year ? `${year}년` : ""}</span></li>`;
  }).join("") || `<li class="empty-option" aria-disabled="true">맞는 소설이 없습니다. 다른 표기로 찾아보세요.</li>`;
  $("novel-search").setAttribute("aria-activedescendant", found.length ? "opt-0" : "");
}

function moveOption(step) {
  const items = [...$("novel-options").querySelectorAll("li[data-id]")];
  if (!items.length) return;
  activeOption = (activeOption + step + items.length) % items.length;
  items.forEach((li, i) => li.setAttribute("aria-selected", String(i === activeOption)));
  items[activeOption].scrollIntoView({ block: "nearest" });
  $("novel-search").setAttribute("aria-activedescendant", items[activeOption].id);
}

function pickOption(li) {
  if (!li?.dataset.id) return;
  $("novel-search").value = "";
  renderOptions();
  $("novel-search").blur();
  go(`#/novel/${encodeURIComponent(li.dataset.id)}`);
}

// ── 첫 화면 책장 ────────────────────────────────────────────────────
function renderShelf() {
  const byTitle = new Map(state.novels.map((n) => [n.label.replace(/ \(\d{4}\)$/, ""), n]));
  $("shelf").innerHTML = SHELF.filter(([t]) => byTitle.has(t)).map(([t, c, h, w]) => {
    const n = byTitle.get(t);
    const year = (n.label.match(/\((\d{4})\)$/) || [])[1] || "";
    const name = `${baseTitle(t)}${year ? ` (${year}년)` : ""}`;
    return `<button type="button" class="spine" data-id="${esc(n.id)}" style="--c:${c};--h:${h}px;--w:${w}px" ` +
      `title="${esc(name)}" aria-label="${esc(name)} 열기">${esc(baseTitle(t))}</button>`;
  }).join("");
}

// ── 소설 화면 ───────────────────────────────────────────────────────
async function openNovel(id) {
  if (state.item?.id === id) { renderNovel(false); return; }
  setBusy(true);
  showBanner("");
  state.item = null;
  $("novel-title").textContent = "소설을 펼치는 중";
  $("novel-facts").innerHTML = $("novel-genres").innerHTML = $("novel-films").innerHTML = "";
  $("screen-label").textContent = "";
  $("thread").innerHTML = `<p class="thinking">이 소설과 영화의 위키백과 문서를 확인하는 중</p>`;
  $("suggest").innerHTML = "";
  try {
    state.item = await api(`/api/novels/${encodeURIComponent(id)}/open`, { method: "POST" });
    state.tab = "ask";
    if (state.item.newly_collected.length) {
      showBanner(`처음 연 소설이라 문서 ${state.item.newly_collected.length}건을 모았습니다: ${titlesText(state.item.newly_collected)}`, "info");
    }
  } catch (err) {
    showBanner(err.message);
    $("thread").innerHTML = "";
    setBusy(false);
    return;
  }
  setBusy(false);
  renderNovel(true);
}

function renderNovel(opening) {
  const item = state.item;
  if (!item) return;
  document.title = `${baseTitle(item.title)} — 원작과 각색`;
  $("novel-title").textContent = baseTitle(item.title);

  const facts = [];
  if (item.author) facts.push(["지은이", item.author]);
  if (item.year) facts.push(["출간", `${item.year}년`]);
  if (item.country) facts.push(["원작", item.country]);
  $("novel-facts").innerHTML = facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("");
  $("novel-genres").innerHTML = item.genres.slice(0, 5)
    .map((g) => `<li>${esc(g.replace(/(을|를) (소재|배경)로 한 소설$/, " $2"))}</li>`).join("");
  $("novel-wiki").href = item.url;

  const comparable = item.films.filter((f) => f.comparable).length;
  $("screen-label").textContent = !item.films.length ? "영화화 정보가 없습니다"
    : comparable ? `영화 ${item.films.length}편 가운데 밝은 칸 ${comparable}편은 원작과 비교할 수 있습니다`
    : `영화 ${item.films.length}편이 있지만 위키백과 문서가 없어 비교할 수는 없습니다`;
  $("novel-films").innerHTML = item.films.slice(0, 12).map((f) => {
    const name = f.title.replace(/\s*\([^)]*영화\)$/, "");
    return `<li class="frame${f.comparable ? "" : " off"}"${f.comparable ? "" : ' title="위키백과 영화 문서가 없어 비교할 수 없습니다"'}>` +
      `<span class="y">${esc(f.year ?? "연도 미상")}</span><span class="t">${esc(name)}</span></li>`;
  }).join("") || `<li class="reel-empty">아직 알려진 영화가 없습니다</li>`;

  if (opening) {
    const spread = $("spread");
    spread.classList.remove("opening");
    void spread.offsetWidth;
    spread.classList.add("opening");
  }
  renderDocs();
  setTab(state.tab);
}

function setTab(tab) {
  state.tab = tab;
  for (const t of ["ask", "compare", "sources"]) {
    $(`tab-${t}`).setAttribute("aria-selected", String(t === tab));
    $(`panel-${t}`).hidden = t !== tab;
  }
  if (tab === "ask") renderThread();
  if (tab === "compare") renderCompare();
}

// ── 질문하기 (F2009) ────────────────────────────────────────────────
function renderThread() {
  const item = state.item;
  const messages = state.chats[item.id] || [];
  $("thread").innerHTML = messages.map(messageHtml).join("");
  $("clear-btn").hidden = !messages.length;
  $("suggest").innerHTML = messages.length ? "" :
    `<p>이렇게 물어볼 수 있어요</p>` + item.examples.map((q) => `<button type="button" class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("");
}

function messageHtml(m) {
  if (m.role === "user") return `<p class="q">${esc(m.content)}</p>`;
  const note = m.note ? `<p class="status">${esc(m.note)}</p>` : "";
  return `<div class="a">${note}<div class="body">${renderBody(m.content)}</div>${sourcesHtml(m.sources)}</div>`;
}

async function askQuestion(question) {
  const item = state.item;
  question = question.trim();
  if (!item || !question || state.busy) return;
  const messages = (state.chats[item.id] ||= []);
  messages.push({ role: "user", content: question });
  renderThread();
  $("suggest").innerHTML = "";
  const pending = document.createElement("div");
  pending.className = "a";
  // 한 번의 요청 안에서 문서 수집과 답변 작성이 이어진다. (F2012)
  pending.innerHTML = `<p class="thinking">관련 문서를 찾고 답을 쓰는 중</p>`;
  $("thread").appendChild(pending);
  pending.scrollIntoView({ block: "nearest" });
  setBusy(true);
  try {
    const res = await postJson("/api/ask", { item_id: item.id, question });
    const note = res.newly_collected.length
      ? `이 질문을 위해 문서 ${res.newly_collected.length}건을 더 찾았습니다: ${titlesText(res.newly_collected)}` : "";
    messages.push({ role: "assistant", content: res.answer, sources: res.sources, note });
    saveChats();
    if (res.newly_collected.length) refreshDocs();
    renderThread();
  } catch (err) {
    pending.classList.add("error");
    pending.innerHTML = `<div class="body">${esc(err.message)}</div>`;
    messages.pop();
  } finally {
    setBusy(false);
    $("question").focus();
  }
}

function autosize(el) {
  el.style.height = "auto";
  el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
}

// ── 원작과 영화 비교 (F2010) ────────────────────────────────────────
function renderCompare() {
  const item = state.item;
  const films = item.films.filter((f) => f.comparable);
  if (!films.length) {
    $("compare-pick").innerHTML = `<p class="empty">이 소설은 위키백과 문서가 있는 영화가 없어 원작과 비교할 수 없습니다. 질문하기에서 원작에 대해 물어보세요.</p>`;
    $("compares").innerHTML = "";
    return;
  }
  if (!films.some((f) => f.wiki_title === state.film[item.id])) {
    state.film[item.id] = films.reduce((a, b) => ((b.year || 0) > (a.year || 0) ? b : a)).wiki_title;
  }
  const chosen = state.film[item.id];
  $("compare-pick").innerHTML = `<p>어느 영화와 비교할까요?</p>` +
    films.map((f) => `<button type="button" class="film-choice" data-film="${esc(f.wiki_title)}" aria-pressed="${f.wiki_title === chosen}">` +
      `${esc(f.wiki_title)}</button>`).join("") +
    `<button type="button" class="btn-ink" id="compare-go">비교표 만들기</button>`;
  const list = state.compares[item.id] || [];
  $("compares").innerHTML = list.length ? list.map(compareHtml).join("") :
    `<p class="empty">줄거리 전개, 결말, 주요 인물, 시대·공간 배경을 원작 문서와 영화 문서의 근거로 나란히 놓습니다.</p>`;
}

function compareHtml(c) {
  const body = renderBody(c.content).replace(/<table>/g, '<div class="table-wrap"><table>').replace(/<\/table>/g, "</table></div>");
  return `<article class="compare"><h2>원작과 「${esc(c.film_title)}」</h2><div class="body">${body}</div>${sourcesHtml(c.sources)}</article>`;
}

async function makeCompare() {
  const item = state.item;
  if (!item || state.busy) return;
  const box = document.createElement("p");
  box.className = "thinking";
  box.textContent = "원작 문서와 영화 문서를 항목별로 맞대어 보는 중";
  $("compares").prepend(box);
  setBusy(true);
  try {
    const res = await postJson("/api/compare", { item_id: item.id, film_title: state.film[item.id] });
    (state.compares[item.id] ||= []).unshift(res);
    setBusy(false);
    renderCompare();
  } catch (err) {
    box.className = "banner";
    box.textContent = err.message;
    setBusy(false);
  }
}

// ── 근거 자료 (F2016) ───────────────────────────────────────────────
function renderDocs() {
  const docs = state.item.documents;
  $("doc-count").textContent = docs.length;
  $("doc-list").innerHTML = docs.map((d) => {
    const k = kindOf(d.label);
    return `<li><span>${esc(d.title)}</span><span class="kind ${k.cls}">${esc(k.name)}</span></li>`;
  }).join("") || `<li>아직 모은 문서가 없습니다. 질문하면 필요한 문서를 찾아 모읍니다.</li>`;
}

async function refreshDocs() {
  try {
    state.item.documents = await api(`/api/novels/${encodeURIComponent(state.item.id)}/documents`);
    renderDocs();
  } catch { /* 목록 갱신 실패는 넘긴다. 소설을 다시 열면 새로 받는다. */ }
}

async function findPapers() {
  const item = state.item;
  if (!item || state.busy) return;
  $("source-note").innerHTML = `<span class="thinking">이 소설을 다룬 공개 논문을 찾는 중 (1분 안팎 걸립니다)</span>`;
  setBusy(true);
  try {
    const res = await api(`/api/novels/${encodeURIComponent(item.id)}/papers`, { method: "POST" });
    $("source-note").textContent = res.indexed.length
      ? `논문 ${res.indexed.length}편을 근거에 넣었습니다: ${titlesText(res.indexed, 2)}`
      : res.cached ? "이미 찾아 둔 소설입니다. 넣어 둔 논문은 위 목록에 있습니다."
      : "이용 조건(CC 라이선스)을 확인할 수 있는 논문 PDF를 찾지 못했습니다.";
    item.documents = res.documents;
    renderDocs();
  } catch (err) {
    $("source-note").textContent = err.message;
  } finally {
    setBusy(false);
  }
}

async function uploadPdf(file) {
  const item = state.item;
  if (!item || !file) return;
  $("source-note").innerHTML = `<span class="thinking">「${esc(file.name)}」을(를) 읽어 근거에 넣는 중</span>`;
  const form = new FormData();
  form.append("file", file);
  setBusy(true);
  try {
    const res = await api(`/api/novels/${encodeURIComponent(item.id)}/pdf`, { method: "POST", body: form });
    $("source-note").textContent = {
      indexed: `「${file.name}」을(를) 근거에 넣었습니다. 답변에 쪽 번호와 함께 인용됩니다.`,
      already: "이미 넣어 둔 PDF입니다.",
      empty: "글자를 읽을 수 없는 PDF입니다. 스캔한 이미지 PDF는 쓸 수 없습니다.",
    }[res.status];
    item.documents = res.documents;
    renderDocs();
  } catch (err) {
    $("source-note").textContent = err.message;
  } finally {
    $("pdf-input").value = "";
    setBusy(false);
  }
}

// ── 조건으로 찾기 (F2011) ───────────────────────────────────────────
async function findNovels(condition) {
  condition = condition.trim();
  if (!condition || state.busy) return;
  $("condition").value = condition;
  $("find-result").innerHTML = `<p class="thinking">조건에 맞는 소설을 고르는 중</p>`;
  setBusy(true);
  try {
    const res = await postJson("/api/find", { condition });
    const hits = res.results.map((r) => {
      const m = r.label.match(/^(.*) \((\d{4})\)$/);
      const title = baseTitle(m ? m[1] : r.label);
      return `<li><h3>${esc(title)}${m ? ` <small class="year">${m[2]}</small>` : ""}</h3><p>${esc(r.reason)}</p>` +
        `<button type="button" class="btn-line" data-open="${esc(r.id)}">이 소설에 질문하기</button></li>`;
    }).join("");
    $("find-result").innerHTML = `<p class="parsed">이렇게 이해했습니다: ${esc(res.parsed)}</p>` + (hits
      ? `<ul class="hits">${hits}</ul>`
      : `<p class="empty">조건에 맞는 소설이 없습니다. 조건을 하나 줄여 보세요.</p>`);
  } catch (err) {
    $("find-result").innerHTML = `<p class="banner">${esc(err.message)}</p>`;
  } finally {
    setBusy(false);
  }
}

// ── 시작 ────────────────────────────────────────────────────────────
async function init() {
  $("find-suggest").innerHTML = FIND_EXAMPLES.map((c) => `<button type="button" class="chip" data-find="${esc(c)}">${esc(c)}</button>`).join("");
  try {
    const status = await api("/api/status");
    $("novel-count").textContent = status.meta_count;
    if (status.problem) {
      // 색인 없음 · 키 누락 안내 (F2012)
      showBanner(status.problem);
      $("novel-search").disabled = true;
      return;
    }
    state.novels = await api("/api/novels");
  } catch (err) {
    showBanner(err.message);
    return;
  }
  renderShelf();
  route();
}

window.addEventListener("hashchange", route);
$("home-btn").addEventListener("click", () => go("#/"));
$("finder-btn").addEventListener("click", () => go("#/finder"));

$("novel-search").addEventListener("input", renderOptions);
$("novel-search").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); moveOption(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveOption(-1); }
  else if (e.key === "Enter" && !e.isComposing) {
    e.preventDefault();
    pickOption($("novel-options").querySelectorAll("li[data-id]")[activeOption]);
  } else if (e.key === "Escape") { $("novel-search").value = ""; renderOptions(); }
});
$("novel-options").addEventListener("mousedown", (e) => { e.preventDefault(); pickOption(e.target.closest("li")); });
$("novel-search").addEventListener("blur", () => { $("novel-options").hidden = true; $("novel-search").setAttribute("aria-expanded", "false"); });
$("novel-search").addEventListener("focus", () => { if ($("novel-search").value.trim()) renderOptions(); });

document.querySelector(".tabs").addEventListener("click", (e) => {
  const tab = e.target.closest("[role=tab]");
  if (tab && !state.busy && state.item) setTab(tab.id.replace("tab-", ""));
});

document.addEventListener("click", (e) => {
  const spine = e.target.closest(".spine");
  if (spine) return go(`#/novel/${encodeURIComponent(spine.dataset.id)}`);
  const open = e.target.closest("[data-open]");
  if (open) return go(`#/novel/${encodeURIComponent(open.dataset.open)}`);
  const ask = e.target.closest("[data-q]");
  if (ask) return askQuestion(ask.dataset.q);
  const find = e.target.closest("[data-find]");
  if (find) return findNovels(find.dataset.find);
  const goto = e.target.closest("[data-go]");
  if (goto) return go(`#/${goto.dataset.go}`);
  const film = e.target.closest("[data-film]");
  if (film && !state.busy) { state.film[state.item.id] = film.dataset.film; return renderCompare(); }
  if (e.target.closest("#compare-go")) return makeCompare();
});

$("ask-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("question").value;
  $("question").value = "";
  autosize($("question"));
  askQuestion(q);
});
$("question").addEventListener("input", (e) => autosize(e.target));
$("question").addEventListener("keydown", (e) => {
  // Enter로 보내고 Shift+Enter로 줄을 바꾼다. 한글 조합 중의 Enter는 무시한다.
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("ask-form").requestSubmit(); }
});
$("clear-btn").addEventListener("click", () => {
  if (!state.item) return;
  delete state.chats[state.item.id];
  saveChats();
  renderThread();
});
$("find-form").addEventListener("submit", (e) => { e.preventDefault(); findNovels($("condition").value); });
$("papers-btn").addEventListener("click", findPapers);
$("pdf-input").addEventListener("change", (e) => uploadPdf(e.target.files[0]));

init();
