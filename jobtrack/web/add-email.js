// File mail that sync missed: find it by link or search, say what it is, and
// choose the application it belongs to.
import { write } from "./api.js";
import { $, escapeHTML as e, fullDate, gmailLink, labels, toast } from "./ui.js";
import { applicationPicker, applicationSummary } from "./picker.js";

const kinds = ["applied", "assessment", "interview", "offer", "rejected", "outreach"];
let context, emails, destination;

const say = (message) => {
  $("email-result").textContent = message;
  $("email-result").hidden = !message;
  $("email-result").classList.toggle("error", Boolean(message));
};
const byId = (id) => context.apps.find((a) => a.id === id);

function emailRow(mail, i) {
  const where = mail.current_id
    ? `Already in ${byId(mail.current_id)?.company || "another category"}`
    : mail.ignored
      ? "Ignored by sync"
      : mail.own
        ? "Sent by you"
        : "";
  return `<li class="found-email"><input type="checkbox" id="mail-${i}" ${mail.own || mail.current_id ? "" : "checked"}><label for="mail-${i}"><strong>${e(mail.subject || "(No subject)")}</strong><small>${e(mail.sender)} · ${e(fullDate(mail.date))}</small><small>${e(mail.snippet)}</small>${where ? `<em>${e(where)}</em>` : ""}</label><select aria-label="What this email is">${mail.kind ? "" : '<option value="">What is it?</option>'}${kinds.map((k) => `<option value="${k}" ${mail.kind === k ? "selected" : ""}>${labels[k]}</option>`).join("")}</select>${gmailLink(mail.gmail_url)}</li>`;
}

// destination: an application id, "new", or null while the user still has to pick.
function showDestination() {
  say("");
  const slot = $("email-destination");
  const app = byId(destination);
  const first = emails.find((m) => m.company) || {};
  const likely = [...new Set(emails.flatMap((m) => m.candidates))]
    .map(byId)
    .filter(Boolean);
  slot.innerHTML = app
    ? `<div class="picker-row">${applicationSummary(app)}</div>`
    : destination === "new"
      ? `<div class="form-grid"><label>Company<input id="email-company" maxlength="200" value="${e(first.company)}"></label><label>Role<input id="email-role" maxlength="300" value="${e(first.role)}" placeholder="Optional"></label></div>`
      : `<p class="section-hint">Which application is this?</p><div class="question-choices">${likely.map((a) => `<button type="button" class="picker-row" data-pick="${a.id}">${applicationSummary(a)}</button>`).join("")}</div>`;
  slot.insertAdjacentHTML(
    "beforeend",
    `<div class="question-actions"><button type="button" class="button" data-pick="other">Choose an application…</button>${destination === "new" ? "" : '<button type="button" class="button" data-pick="new">New application</button>'}</div><div class="question-picker"></div>`,
  );
}

function choose(event) {
  const button = event.target.closest("[data-pick]");
  if (!button) return;
  const pick = button.dataset.pick;
  if (pick !== "other") {
    destination = pick === "new" ? "new" : Number(pick);
    return showDestination();
  }
  const slot = $("email-destination").querySelector(".question-picker");
  applicationPicker(slot, {
    apps: context.apps,
    company: emails.find((m) => m.company)?.company,
    action: "Use",
    onChoose: (id) => {
      destination = id;
      showDestination();
    },
    onCancel: () => {
      slot.innerHTML = "";
      button.focus();
    },
  });
}

async function add(button) {
  say("");
  const rows = [...document.querySelectorAll(".found-email")];
  const picked = rows
    .map((row, i) => ({
      id: emails[i].id,
      kind: row.querySelector("select").value,
      on: row.querySelector("input").checked,
    }))
    .filter((m) => m.on);
  if (!picked.length) return say("Tick at least one email.");
  if (picked.some((m) => !m.kind)) return say("Say what each ticked email is.");
  if (destination === null) return say("Choose the application it belongs to.");
  const company = $("email-company")?.value.trim();
  if (destination === "new" && !company) return say("Name the company.");
  button.disabled = true;
  try {
    const { application_id } = await write("/api/emails/add", {
      emails: picked.map(({ id, kind }) => ({ id, kind })),
      application_id: destination === "new" ? null : destination,
      company,
      role: $("email-role")?.value.trim(),
    });
    $("email-dialog").close();
    await context.done(application_id);
    toast("Email added.");
  } catch (error) {
    say(error.message);
    button.disabled = false;
  }
}

async function find(event) {
  event.preventDefault();
  say("");
  const button = event.submitter;
  button.disabled = true;
  $("email-found").innerHTML = "";
  try {
    ({ emails } = await write("/api/emails/find", { query: $("email-query").value }));
    if (!emails.length) return say("No email matched. Try fewer or different words.");
    destination =
      context.target ??
      emails.map((m) => m.suggested_id).find((id) => id && byId(id)) ??
      (emails.some((m) => m.candidates.length) ? null : "new");
    $("email-found").innerHTML =
      `<ul class="found-emails">${emails.map(emailRow).join("")}</ul><h3>Add to</h3><div id="email-destination"></div><div class="modal-footer"><button type="button" class="button button-primary" id="email-add">Add ticked emails</button></div>`;
    showDestination();
    $("email-destination").addEventListener("click", choose);
    $("email-add").addEventListener("click", (click) => add(click.currentTarget));
  } catch (error) {
    say(error.message);
  } finally {
    button.disabled = false;
  }
}

/** `target` preselects an application; `done(id)` runs after adding. */
export function openAddEmail({ apps, target = null, done }) {
  context = { apps, target, done };
  $("email-find").onsubmit = find;
  $("email-query").value = "";
  $("email-found").innerHTML = "";
  say("");
  $("email-dialog").showModal();
  $("email-query").focus();
}
