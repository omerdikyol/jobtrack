// Overview questions: mail that may belong to another application, and second
// applications filed inside an earlier one.
import { api, write } from "./api.js";
import { $, escapeHTML as e, badge, fullDate, gmailLink, toast } from "./ui.js";
import { applicationPicker, applicationSummary } from "./picker.js";

// Collapse state survives reloads; the count stays visible while collapsed.
function setQuestionsCollapsed(collapsed) {
  $("questions-panel").classList.toggle("collapsed", collapsed);
  $("questions").hidden = collapsed;
  const toggle = $("questions-toggle");
  toggle.setAttribute("aria-expanded", String(!collapsed));
  toggle.title = collapsed ? "Show questions" : "Hide questions";
  toggle.setAttribute("aria-label", toggle.title);
}
setQuestionsCollapsed(localStorage.getItem("jobtrack-questions-collapsed") === "1");
$("questions-toggle").addEventListener("click", () => {
  const collapsed = !$("questions-panel").classList.contains("collapsed");
  localStorage.setItem("jobtrack-questions-collapsed", collapsed ? "1" : "0");
  setQuestionsCollapsed(collapsed);
});

export function renderQuestions(questions, apps, refresh) {
  const byId = new Map(apps.map((a) => [a.id, a]));
  const items = questions.filter((q) => byId.has(q.application_id));
  $("questions-panel").hidden = !items.length;
  $("questions-count").textContent = items.length;
  $("questions").innerHTML = items
    .map((q, i) => {
      const current = byId.get(q.application_id);
      const split = q.type === "split";
      const title = split
        ? `You applied to ${current.company} again. Track it separately?`
        : "Which application is this email about?";
      const choices = split
        ? ""
        : `<div class="question-choices">${q.candidates
            .map((id) => byId.get(id))
            .filter(Boolean)
            .map(
              (a) =>
                `<button type="button" class="picker-row" data-answer="${a.id}">${applicationSummary(a)}</button>`,
            )
            .join("")}</div>`;
      const actions = split
        ? `<button type="button" class="button button-primary" data-answer="split">Make it a new application</button><button type="button" class="button" data-answer="keep">Keep as one</button>`
        : `<button type="button" class="button" data-answer="other">Choose another…</button><button type="button" class="button" data-answer="keep">None of these</button>`;
      return `<article class="question" data-question="${i}"><h3>${e(title)}</h3><div class="question-mail">${badge(q.kind)}<span><strong>${e(q.subject || "(No subject)")}</strong><small>${e(q.sender)} · ${e(fullDate(q.date))}</small>${q.snippet ? `<small>${e(q.snippet)}</small>` : ""}</span></div><div class="question-links"><button type="button" class="text-button" data-app="${current.id}">${split ? "See the current timeline" : "See what it created"}</button>${gmailLink(q.gmail_url)}</div>${choices}<div class="question-actions">${actions}</div><div class="question-picker"></div></article>`;
    })
    .join("");
  for (const card of $("questions").children) {
    const q = items[card.dataset.question];
    const url = `/api/reviews/${encodeURIComponent(q.message_id)}`;
    const send = async (request, done, button) => {
      button.disabled = true;
      try {
        await request();
        await refresh();
        toast(done);
      } catch (error) {
        toast(error.message);
        button.disabled = false;
      }
    };
    const move = (id, button) =>
      send(
        () => write(`${url}/accept`, { target_id: id }),
        "Email moved to that application.",
        button,
      );
    card.addEventListener("click", (event) => {
      const button = event.target.closest("[data-answer]");
      if (!button) return;
      const answer = button.dataset.answer;
      if (answer === "keep")
        send(
          () => api(`${url}/dismiss`, { method: "POST" }),
          "Kept as it is.",
          button,
        );
      else if (answer === "split")
        send(
          () => write(`${url}/accept`, {}),
          "New application created.",
          button,
        );
      else if (answer === "other") {
        const slot = card.querySelector(".question-picker");
        const current = byId.get(q.application_id);
        applicationPicker(slot, {
          apps: apps.filter((a) => a.id !== current.id),
          company: current.company,
          action: "Move to",
          onChoose: move,
          onCancel: () => {
            slot.innerHTML = "";
            button.focus();
          },
        });
      } else move(Number(answer), button);
    });
  }
}
