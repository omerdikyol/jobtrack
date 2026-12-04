// Two pieces of the page that act out what jobtrack does to each email:
// - the hero letter's stamp keeps postmarking it with a stage;
// - in the sort section, scrolling moves each email in an inbox list across to its stage's column on a board,
//   stamped on the way. Invented companies. Reduced motion, or no sticky support, shows the sorted board.
"use strict";
(() => {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const STAGES = [["applied", "Applied"], ["assessment", "Assessment"], ["interview", "Interview"], ["offer", "Offer"], ["rejected", "Rejected"]];

  // ---- Stamp
  const stamp = document.getElementById("stamp"), letter = stamp && stamp.closest(".letter");
  if (stamp && !reduce) {
    const order = ["applied", "assessment", "interview", "offer", "rejected"];
    let i = 2;
    setInterval(() => {
      if (document.hidden) return;
      i = (i + 1) % order.length;
      const [key, label] = STAGES.find((s) => s[0] === order[i]);
      stamp.style.setProperty("--c", `var(--${key})`);
      stamp.querySelector("b").textContent = label;
      stamp.classList.remove("thump"); letter.classList.remove("jolt");
      void stamp.offsetWidth;
      stamp.classList.add("thump"); letter.classList.add("jolt");
    }, 2600);
  }

  // ---- Sort
  const grid = document.getElementById("sort-grid");
  if (!grid) return;
  const MAIL = [
    ["Nordvale Careers", "Thanks for applying: Backend Engineer", "Nordvale", "applied"],
    ["Quorix Recruiting", "Your coding challenge", "Quorix", "assessment"],
    ["Brightline Talent", "An update on your application", "Brightline", "rejected"],
    ["Larkspur Labs", "Can we speak on Thursday?", "Larkspur", "interview"],
    ["Tessel Jobs", "Application received: Data Engineer", "Tessel", "applied"],
    ["Halden & Co", "Take-home exercise inside", "Halden", "assessment"],
    ["Quorix Recruiting", "Interview invitation: Platform", "Quorix", "interview"],
    ["Morrow Health", "We received your application", "Morrow", "applied"],
    ["Larkspur Labs", "Offer: Frontend Developer", "Larkspur", "offer"],
  ];
  const inSlots = document.getElementById("in-slots"), board = document.getElementById("s-board"), layer = document.getElementById("s-cards");
  const left = document.getElementById("s-left"), section = document.getElementById("sort");
  const cols = {};
  for (const [key, label] of STAGES) {
    const col = document.createElement("div"); col.className = "col"; col.style.setProperty("--c", `var(--${key})`);
    col.innerHTML = `<div class="col-h"><i></i><span>${label}</span><b>0</b></div><ol class="slots"></ol>`;
    board.append(col);
    cols[key] = { el: col, list: col.querySelector("ol"), count: col.querySelector("b"), n: 0 };
  }
  const label = Object.fromEntries(STAGES);
  const cards = MAIL.map(([from, subject, company, stage]) => {
    const li = document.createElement("li"); inSlots.append(li);
    const target = document.createElement("li"); cols[stage].list.append(target);
    const card = document.createElement("div"); card.className = "card"; card.style.setProperty("--c", `var(--${stage})`);
    card.innerHTML = `<div class="full"><b></b><span></span></div><div class="mini"><i></i><span></span></div><em class="mark"></em>`;
    card.querySelector(".full b").textContent = from;
    card.querySelector(".full span").textContent = subject;
    card.querySelector(".mini span").textContent = company;
    card.querySelector(".mark").textContent = label[stage];
    layer.append(card);
    return { card, from: li, to: target, stage, a: null, b: null };
  });

  const box = (el, g) => { const r = el.getBoundingClientRect(); return { x: r.left - g.left, y: r.top - g.top, w: r.width, h: r.height }; };
  function measure() {
    const g = grid.getBoundingClientRect();
    for (const c of cards) { c.a = box(c.from, g); c.b = box(c.to, g); }
  }
  const ease = (t) => t * t * (3 - 2 * t);
  const clamp = (v) => Math.max(0, Math.min(1, v));
  let lastP = -1;
  function show(p) {
    if (p === lastP) return; lastP = p;
    for (const k in cols) cols[k].n = 0;
    let unread = 0;
    cards.forEach((c, i) => {
      const t = clamp((p - (0.04 + i * 0.095)) / 0.13), e = ease(t);   // about one card in the air at a time
      const x = c.a.x + (c.b.x - c.a.x) * e, y = c.a.y + (c.b.y - c.a.y) * e - Math.sin(Math.PI * e) * 46;
      const w = c.a.w + (c.b.w - c.a.w) * e, h = c.a.h + (c.b.h - c.a.h) * e;
      const s = c.card.style;
      s.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${(Math.sin(Math.PI * e) * -4).toFixed(2)}deg)`;
      s.width = `${w.toFixed(1)}px`; s.height = `${h.toFixed(1)}px`;
      s.zIndex = t > 0 && t < 1 ? 2 : 1;
      // the full email fades into the compact board card as it travels; the postmark shows while in flight
      c.card.querySelector(".full").style.opacity = String(clamp(1 - e * 1.8));
      c.card.querySelector(".mini").style.opacity = String(clamp((e - 0.45) * 1.8));
      const mark = c.card.querySelector(".mark");
      mark.style.opacity = String(t <= 0 ? 0 : clamp(t * 6) * clamp((0.6 - t) * 5));   // stamped on take-off, gone before the card shrinks
      mark.style.scale = String(1 + clamp(0.15 - t) * 6);
      c.card.classList.toggle("landed", t >= 1);
      c.from.classList.toggle("read", t > 0);
      if (t >= 1) cols[c.stage].n++;
      if (t <= 0) unread++;
    });
    for (const k in cols) cols[k].count.textContent = cols[k].n;
    left.textContent = unread ? `${unread} unread` : "all sorted";
  }

  const pinned = !reduce && getComputedStyle(section.querySelector(".sort-stage")).position === "sticky";
  measure();
  if (!pinned) { show(1); addEventListener("resize", () => { measure(); lastP = -1; show(1); }); return; }
  let queued = false;
  const progress = () => {
    const r = section.getBoundingClientRect();
    return clamp(-r.top / ((r.height - innerHeight) * 0.9));   // sorted a little before the pin lets go
  };
  const onScroll = () => {
    if (queued) return; queued = true;
    requestAnimationFrame(() => { queued = false; show(progress()); });
  };
  addEventListener("scroll", onScroll, { passive: true });
  addEventListener("resize", () => { measure(); lastP = -1; show(progress()); });
  show(progress());
})();
