"""Turn an Ear Check round into ONE page that works with no connection to the PC (e.g. away from home).

The clips are put inside the page. Answers stay on the phone (and survive closing the page where the browser allows);
at the end (or any time, from the top bar) "Copy answers" puts them on the clipboard to paste back into the chat.
Then:  python training/import_answers.py <round> <file with the pasted text>

Writes logs/earcheck/<round>/ear-check-<round>.html. Nothing is played.
"""
import base64, json, os, sys

PC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ROUNDS = os.path.join(PC, "logs", "earcheck")
name = sys.argv[1] if len(sys.argv) > 1 else max(
    (d for d in os.listdir(ROUNDS) if os.path.exists(os.path.join(ROUNDS, d, "round.json"))),
    key=lambda d: os.path.getmtime(os.path.join(ROUNDS, d, "round.json")))
rdir = os.path.join(ROUNDS, name)
rnd = json.load(open(os.path.join(rdir, "round.json"), encoding="utf-8"))
clips = {}
for it in rnd["items"]:
    for c in list(it["clips"].values()) + ([it["original"]] if it.get("original") else []):
        with open(os.path.join(rdir, "clips", c), "rb") as f:
            clips[c] = "data:audio/mpeg;base64," + base64.b64encode(f.read()).decode()

html = open(os.path.join(PC, "muteharam_pc", "earcheck_app.html"), encoding="utf-8").read()

# answers already given (pasted back earlier, in answers.jsonl) start the page filled in; the phone's own saved
# answers win over these
seed = {}
if os.path.exists(os.path.join(rdir, "answers.jsonl")):
    for line in open(os.path.join(rdir, "answers.jsonl"), encoding="utf-8"):
        a = json.loads(line)
        if not a.get("unfinished"):
            seed[a["item"]] = {k: a.get(k) for k in ("item", "round", "marks", "dull", "missing", "choice", "note")}

shim = """<script>
// Offline Ear Check: the round and clips are inside this page; answers are kept on this phone.
const ROUND = %s;
const CLIPS = %s;
const KEY = "earcheck-" + ROUND.round;
let SAVED = %s;
try { Object.assign(SAVED, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) {}
function keep() { try { localStorage.setItem(KEY, JSON.stringify(SAVED)); } catch (e) {} }
function answersText() {
  const all = Object.values(SAVED).map(a => Object.assign({}, a));
  // the clip on screen counts too if anything was done on it (marks, flags or a note), marked "unfinished"
  if (typeof ans !== "undefined" && ans && !SAVED[ans.item] &&
      ((ans.note || "").trim() || Object.values(ans.marks || {}).some(m => m.length) ||
       Object.values(ans.dull || {}).some(Boolean) || Object.values(ans.missing || {}).some(Boolean)))
    all.push(Object.assign({ unfinished: true }, ans));
  return "EARCHECK " + ROUND.round + " " + JSON.stringify(all.map(a =>
    Object.assign({ i: a.item, m: a.marks, d: a.dull, x: a.missing, c: a.choice, n: a.note || "" }, a.unfinished ? { u: 1 } : {})));
}
function oldStyleCopy(ta) {                      // works where the newer clipboard is blocked (pages opened as files)
  ta.focus(); ta.select(); ta.setSelectionRange(0, ta.value.length);
  try { return document.execCommand("copy"); } catch (e) { return false; }
}
async function copyAnswers() {
  const t = answersText();
  try { await navigator.clipboard.writeText(t); alert("Copied. Paste it into the chat with Claude."); return; } catch (e) {}
  const old = document.getElementById("copybox"); if (old) old.remove();
  const box = document.createElement("div"); box.className = "msg"; box.id = "copybox";
  box.innerHTML = "<b>Your answers</b>Tap the button to copy them, then paste into the chat with Claude.";
  const btn = document.createElement("button"); btn.textContent = "Copy to clipboard";
  btn.style.cssText = "display:block;width:100%%;margin:10px 0;padding:14px;border-radius:10px;border:1px solid var(--teal);background:var(--teal-deep);font-weight:600";
  const ta = document.createElement("textarea"); ta.value = t; ta.readOnly = true;
  ta.style.cssText = "width:100%%;box-sizing:border-box;height:30vh;font-size:12px";
  const close = document.createElement("button"); close.textContent = "Close";
  close.style.cssText = "display:block;width:100%%;margin-top:8px;padding:10px;border-radius:10px;border:1px solid var(--teal-dim);background:transparent";
  btn.onclick = async () => {
    let ok = oldStyleCopy(ta);
    if (!ok) { try { await navigator.clipboard.writeText(t); ok = true; } catch (e) {} }
    btn.textContent = ok ? "Copied ✓  Now paste it into the chat" : "Couldn't copy: press and hold the text, Select all, then Copy";
  };
  close.onclick = () => box.remove();
  box.append(btn, ta, close);
  document.getElementById("app").prepend(box); window.scrollTo(0, 0);
}
const realFetch = window.fetch;
window.fetch = async function (url, opt) {
  const p = String(url).split("?")[0];
  const reply = o => new Response(JSON.stringify(o), { status: 200, headers: { "Content-Type": "application/json" } });
  if (p === "/api/state") return reply({ round: ROUND.round, items: ROUND.items, done: Object.keys(SAVED), answers: SAVED });
  if (p === "/api/answer") { const a = JSON.parse(opt.body); SAVED[a.item] = a; keep(); return reply({ ok: true }); }
  return realFetch(url, opt);
};
document.addEventListener("click", e => { if (e.target.closest("[data-copy]")) copyAnswers(); });
</script>
""" % (json.dumps({"round": rnd["round"], "items": rnd["items"]}), json.dumps(clips), json.dumps(seed))

# clips come from inside the page, not from the PC
html = html.replace('new Audio(q("/clip/" + srcs[k]))', "new Audio(CLIPS[srcs[k]])")
# the finished screen: a button to copy the answers
html = html.replace("Your answers are saved on the PC.</div>'",
                    "Tap the button, then paste into the chat with Claude.<br><br>"
                    "<button data-copy style=\"font-size:1.1em;padding:.8em 1.4em\">Copy answers</button></div>'")
# a way to send what is done so far, any time
html = html.replace("<span>${pos} · about ${mins} min left</span>",
                    "<span>${pos} · about ${mins} min left · <a href=\"#\" data-copy>copy answers so far</a></span>")
html = html.replace("Can\\'t reach the PC</b>Check the address (it needs the ?t= code) and that Ear Check is running.",
                    "Something went wrong</b>Close the page and open it again.")
html = html.replace("Couldn't save that answer on the PC. Check the connection and try again.", "Couldn't save that answer.")
html = html.replace('const T = new URLSearchParams', shim.replace("<script>", "").replace("</script>", "") + '\nconst T = new URLSearchParams', 1)

for must in ("CLIPS[srcs[k]]", "data-copy", "window.fetch ="):
    assert must in html, must
out = os.path.join(rdir, f"ear-check-{name}.html")
open(out, "w", encoding="utf-8").write(html)
print(out, f"{os.path.getsize(out) / 1e6:.1f} MB")
