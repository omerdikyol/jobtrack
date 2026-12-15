// Searchable application chooser, used to merge duplicates and to answer
// "which application is this email about?". Rendered inline: a floating list
// would be clipped by the scrolling detail dialog.
import {
  escapeHTML as e,
  avatar,
  badge,
  outcomeOf,
  fullDate,
  labels,
  stages,
} from "./ui.js";

const plain = (text) =>
  String(text ?? "")
    .toLocaleLowerCase("en")
    .replace(/ı/g, "i")
    .normalize("NFKD")
    .replace(/\p{M}/gu, "");

export const applicationSummary = (a) =>
  `${avatar(a.company)}<span class="picker-main"><strong>${e(a.company)}</strong><small>${e(a.role || "Role not stated")}</small><small class="picker-meta">First seen ${e(fullDate(a.first_seen))} · last activity ${e(fullDate(a.last_event_at))} · ${a.event_count} email${a.event_count === 1 ? "" : "s"}</small></span>${badge(a.status, outcomeOf(a))}`;

export function applicationPicker(root, { apps, company, action, onChoose, onCancel }) {
  const home = plain(company);
  const sameCompany = (a) => home && plain(a.company) === home;
  const sorted = [...apps].sort(
    (x, y) =>
      sameCompany(y) - sameCompany(x) ||
      y.last_event_at.localeCompare(x.last_event_at),
  );
  const statuses = [...stages, "ghosted"].filter((s) =>
    apps.some((a) => a.status === s),
  );
  root.innerHTML = `<div class="picker"><div class="picker-tools"><input type="search" class="picker-search" placeholder="Search company or role" aria-label="Search applications"><select class="picker-status" aria-label="Filter by stage"><option value="">Every stage</option>${statuses.map((s) => `<option value="${s}">${labels[s]}</option>`).join("")}</select><select class="picker-sort" aria-label="Sort applications"><option value="">Same company, then recent</option><option value="company">Company A–Z</option><option value="applied">Newest application</option></select></div><div class="picker-count" role="status"></div><div class="picker-list" role="listbox" aria-label="Applications"></div><div class="picker-footer"><button type="button" class="button button-primary picker-confirm" disabled>${e(action)}</button><button type="button" class="button picker-cancel">Cancel</button></div></div>`;
  const part = (name) => root.querySelector(`.picker-${name}`);
  let shown = [],
    chosen = null;
  const mark = () => {
    for (const row of part("list").children)
      row.setAttribute("aria-selected", String(row.dataset.id === String(chosen)));
    const app = shown.find((a) => a.id === chosen);
    part("confirm").disabled = !app;
    part("confirm").textContent = app ? `${action} ${app.company}` : action;
  };
  const render = () => {
    const terms = plain(part("search").value).split(/\s+/).filter(Boolean);
    const status = part("status").value,
      sort = part("sort").value;
    shown = sorted.filter(
      (a) =>
        (!status || a.status === status) &&
        terms.every((t) => plain(`${a.company} ${a.role}`).includes(t)),
    );
    if (sort === "company")
      shown.sort((x, y) => x.company.localeCompare(y.company));
    if (sort === "applied")
      shown.sort((x, y) => y.first_seen.localeCompare(x.first_seen));
    part("count").textContent = `${shown.length} of ${apps.length} applications`;
    part("list").innerHTML = shown
      .map(
        (a) =>
          `<button type="button" role="option" class="picker-row" data-id="${a.id}">${applicationSummary(a)}</button>`,
      )
      .join("");
    mark();
  };
  const choose = (id) => {
    chosen = id;
    mark();
  };
  part("search").addEventListener("input", render);
  part("status").addEventListener("change", render);
  part("sort").addEventListener("change", render);
  part("list").addEventListener("click", (event) => {
    const row = event.target.closest(".picker-row");
    if (row) choose(Number(row.dataset.id));
  });
  part("confirm").addEventListener("click", () => onChoose(chosen, part("confirm")));
  part("cancel").addEventListener("click", onCancel);
  root.firstChild.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      // Otherwise the surrounding dialog closes too.
      event.preventDefault();
      event.stopPropagation();
      return onCancel();
    }
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step && !event.target.matches("select") && shown.length) {
      event.preventDefault();
      const at = shown.findIndex((a) => a.id === chosen);
      const next = Math.min(shown.length - 1, Math.max(0, at + step));
      choose(shown[next].id);
      part("list").children[next].scrollIntoView({ block: "nearest" });
    }
    if (event.key === "Enter" && event.target === part("search")) {
      event.preventDefault();
      if (!chosen && shown.length) choose(shown[0].id);
      else part("confirm").focus();
    }
  });
  render();
  part("search").focus();
}
