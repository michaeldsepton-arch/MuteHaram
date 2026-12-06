# Handoff for Codex (or any assistant taking over)

**Last updated:** 2026-12-05 ~23:00 by Claude (handing over to Codex: Claude usage is running low). Updated when something important changes, not every step.
Older history lives in HANDOFF.md / MORNING.md (October; mostly outdated for the current work).

## 1. The user and how to work with them

- Beginner. Explain everything in plain language, short sentences, no jargon. Give exact commands
  (PowerShell) in code blocks when they must run something. Say what success looks like.
- They often talk from a phone (Remote Control), may be away from home on public guest Wi-Fi.
- **Their ears are the referee.** Detector/metric numbers only decide *which clips to ask about*. Never ship a
  model change because numbers improved; ship only after an Ear Check by ear (see section 4).
- Give progress updates at milestones (they asked for tables of the score checks during training).

## 2. Hard rules (never break these)

1. **Never save, show or look at images/frames** from films (the scene-covering feature). Numbers only.
   Don't keep haram content on the PC. Film *sound* may be saved under `pc/logs/` (gitignored) for
   optimizing, but **never play it to the user** unless they ask (they do ask to hear Ear Check clips).
2. Never install/uninstall anything on their phone or tablets without them present. Nothing may start
   with Windows.
3. Don't bypass website protections (Cloudflare, CAPTCHAs, request signing).
4. **Graphics card (GTX 1070, 8 GB) is shared** with another program of theirs. Default: cap PyTorch at
   `torch.cuda.set_per_process_memory_fraction(0.35)`, step aside when < 2.5 GB is free (scripts do this via
   `polite()` / `be_polite()` and a `pc/logs/train-audio/PAUSE` file). On 2026-12-05 the user said "use all
   resources, I'll tell you if I'm running something" — still keep the step-aside logic.
5. **Design (UI) changes need a mock-up approved by the user first.** Model swaps without UI change don't.
6. **Commit/push only when the user asks.** Commit as:
   `git -c user.name="michaeldsepton-arch" -c user.email="michaeldsepton@gmail.com" commit ...`
7. **Cleanup rule:** after training is finished, delete everything not needed (downloaded film sound,
   pieces, targets, runs, teachers incl. SAM venv, SAM HF cache, old Ear Check rounds). Keep only the winning
   model. Disk has only ~25 GB free.
8. Don't recommend "Auto" mode (Bandit) as the answer: the user found it muffled.

## 3. The project (only what matters now)

MuteHaram removes music from films/shows. PC: `pc/` (Python, mpv player, helper/library web page, Wi-Fi
server for the tablet, browser extension server). "Normal" mode = TIGER-DnR music network
(`pc/models/tiger-dnr/`). The tablet gets cleaned sound from the PC.

Key file: `pc/muteharam_pc/model.py`
- `load_network("music")` = the real, original Normal (used by training and Ear Check tools).
- `load_app_network()` = what the app plays with (engine.py, live_server.py): uses
  **`pc/models/trial-music.safetensors` if that file exists**, else Normal.
- **Right now the trial file = model "s2"** (copy of `runs/s2/best.safetensors`, swapped in 2026-12-05 ~22:30 at
  the user's request; before that it was s1). The helper re-reads the file when a film starts (cache key
  includes the file's time). Delete the file to go back to the original Normal.

## 4. Current work: training a better Normal ("distillation")

Everything lives in `pc/training/` (scripts, tracked in git) and `pc/logs/train-audio/` (data, gitignored).

**Idea:** four "teacher" models (Normal/TIGER, Bandit v2, Kim's Mel-Band RoFormer, Meta SAM-Audio small)
are blended into a "what should be left" answer; one student model at Normal's size/speed learns it.
The user picked the blend recipe by ear: `strict_voicesafe` (in `teachers.py`).

### Done
- Targets built: `pc/logs/train-audio/targets/<film>-x.npy / -y.npy` (790 moments, 17 titles; judging
  titles `ys-s1e8`, `m545611` are never trained on). Built by `build_targets.py` (wrapper `run-targets.sh`).
- **Run s1** (`train_student.py --run s1`, 3000 steps, start = Normal): best = step 1250
  (`runs/s1/best.safetensors`). **Ear Check round-20261205-1335: s1 beat Normal by ear** (A/B 8 vs 2,
  music heard in 6/22 clips vs 11/22) **but dulled/removed voices** 3 times (e.g. "I love you" removed).
- **Run s2 (voice protection), STOPPED at step ~1300 by the user's choice (levelled off)**; its best =
  step 1000 = `runs/s2/best.safetensors`. It was started from s1 like this:
  `python -u training/train_student.py --run s2 --init logs/train-audio/runs/s1/best.safetensors --p-voice 0.35 --p-clean 0.15 --voice-w 2 --updates 1500`
  (keep-going wrapper: `pc/logs/train-audio/run-s2.sh`; log: `pc/logs/train-audio/runs/s2/log.txt`).
  Adds practice mixes with a known answer (music-free talking pieces + music-only pieces) and a penalty on
  voice that goes missing. A copy of the model is kept at every
  score check (`runs/s2/stepNNN.safetensors`); `best.safetensors` = best score.

Score checks so far (higher is better except "lost crispness" and "voice lost"):

| | closeness to blend | music-free untouched | lost crispness | voices kept | voice lost |
|---|---|---|---|---|---|
| Today's Normal | 4.1 | 52.3 | 0.027 | 7.9 | 0.337 |
| s1 | 10.2 | 51.7 | 0.065 | 10.3 | 0.370 |
| s2 step 1000 (in app now) | 9.7 | 49.4 | 0.023 | 10.3 | 0.140 |
| s2 step 1250 | 9.5 | 49.8 | 0.024 | 10.25 | 0.130 |

### Latest ear verdict (round-20261205-2052, s2 vs s1)
About equal on music (music heard in 8 vs 7 of 22 clips), fewer dull voices with s2 (1 vs 3), A/B s2 3 / s1 2 /
same 7. "I love you" scene (m545611 2580 s): s2 kept the voice but left a little music, s1 removed both: neither
solves it. User heard a "stutter" in an s2 clip (m545611 5700 s): most likely the hard seam every 6 s where the
engine joins window centres (`engine.py`: keeps the middle 6 s of each 10 s window, no crossfade) — a crossfade
using the 2 s margins could fix it.

### THE PLAN (agreed with the user 2026-12-05, merged from Claude's and Codex's suggestions) — do it in order

Goal: fix **music UNDER talking**: music leaking through while people talk, and voices (quiet lines, short
words, laughter, breaths) removed along with the music. Music played alone is mostly solved; only tiny leaks
remain there. s2 (in the app) is the baseline to beat. Tell the user in plain language what each step found.

**Step 1 — Stutter test (about 1 h; nothing for the user to hear).**
The user heard a stutter in an s2 Ear Check clip: m545611 at 5700 s (round-20261205-2052, clip t17, "in the
middle"). Suspect: the hard 6 s join (engine keeps the middle 6 s of each 10 s window, no crossfade):
`pc/muteharam_pc/engine.py` (~line 594 / 666) and `clean()` in `pc/training/make_round.py` (~line 35).
Render a longer stretch around 5700 s with s2 twice: normal, and with the joins shifted by 2 s. Measure the
join (e.g. sudden level/spectrum jumps at the seam) — never play it to the user. If the defect moves with the
join: crossfade the two predictions over ~100-250 ms inside the 2 s margins (same number of model calls), in
BOTH engine.py (playback; check seeking still works) and make_round.py's clean(). If it doesn't move, report it.

**Step 2 — New practice recipe in `pc/training/train_student.py` (about half a day).**
Current s2 recipe: 35% known-answer voice mixes (`VoiceMixes`), 15% music-free, 50% teacher-blend scenes.
New starting proportions: **60% known-answer talking+music, 20% teacher scenes, 15% music-free speech/effects,
5% music-only (silence target)**.
- Known-answer mixes: a music-free piece WITH talking (keep its breaths, room sound, effects) + a separate
  music-only piece underneath; the right answer is the whole talking piece. Changes vs now: music levels down to
  much fainter beds (now -12..+6 dB relative; add e.g. -30..-12 dB), place the music so it overlaps the actual
  words inside the 3 s crop, music fading in during a word and continuing through a pause, songs WITH singing,
  the same line over different music. Pieces come from `TN.Pieces` (1,521 talking, 1,186 music pieces).
- Loss for those mixes: compare to the exact original line (samples + short spectrum slices), extra weight on
  slices where word and music overlap; penalize both damaged words and leftover music relative to the music
  that was added. The current `voice_lost` only checks energy in the voice range (a piano note can fill a
  missing syllable) — don't just turn it up.
- Teacher scenes (20%): the strict blend can drop quiet words (its voice protection takes the WEAKER of two
  voice estimates, `teachers.py` ~line 199). Leave out moments the user's answers showed are wrong.
- Music-only (5%): silence target ONLY for clips confirmed to have no dialogue/wanted effects. Use a separate,
  BOUNDED penalty (remaining sound relative to the input music). The normal losses (`train_normal.py`
  ~line 116) divide by the loudness of the wanted output, which is ~0 for silence and explodes.
- Keep: memory-saving (`--no-ckpt` doesn't fit), cap/step-aside, `--init` from s2
  (`logs/train-audio/runs/s2/best.safetensors`), a copy at every score check. Same network = same size/speed.

**Step 3 — Trial run s3 (about 2 h of graphics card).** From s2, 500 updates, copies at 250 and 500
(13 s per update). Write a keep-going wrapper like `pc/logs/train-audio/run-s2.sh`.

**Step 4 — New round builder (2-4 h; can be built while s3 trains).** Problems now: rounds reuse the same few
moments (round 1: 15 of 16 film moments from m545611; the picker defaults to 2 titles, skips clips below a music
threshold, prefers places where the models disagree, so it misses faint background music).
New round = **8 blind A/B pairs + 18 single tap clips = 26 different scenes** (~34 clips heard):
- 18 fresh talking-over-music scenes (whispers, short lines, several speakers, loud talk over faint music,
  quiet talk over loud music), 3 music-only (one a song with singing), 3 music-free (speech/effects that must
  survive), 2 known trouble spots (e.g. m545611 2580 "I love you", 6150).
- Choose titles first, then scenes; rotate titles; keep a history (title + time) so nothing repeats and nearby
  moments of one conversation aren't both picked; some random picks even if the detector scores them low.
- Scenes from the 15 training titles = feedback that may go back into training; scenes from the 2 held-out
  titles (ys-s1e8, m545611) = the blind decision only. Report which titles were heard.
- Keep originals on every clip and the speed button (already in the page).

**Step 5 — Answers become labels (1-2 h).** Store per model + scene + time:
- taps = music there (small time allowance; two taps = a span; notes like "piano notes at the marks" vs
  "between the marks" are different labels);
- "voice dull"/"something missing" = what disappeared (word, breath, footstep) -> more similar known-answer
  practice;
- an A/B winner becomes a (lightly weighted) target ONLY if it got both voice and music right. If both failed
  differently (e.g. "I love you": s1 erased the line, s2 kept it with a little music — the user picked s1),
  record both failures and DON'T use the winner;
- a note with no taps is still information (e.g. "faint music in the background the whole time" = not clean).
- First use labels to choose practice and reject bad teacher targets; no "preference judge" model yet (too few
  answers). Never train on the held-out decision scenes.

**Step 6 — Ear Check s3 vs s2** with the new builder; give the user the offline page (one .html file; they open it on their
phone, often away from home); import answers; summarize in plain language. Release test: on fresh dialogue-over-music scenes,
less music during the words AND the words/breaths/effects still there; music-only and music-free controls OK.
If it wins: copy s3 best to `pc/models/trial-music.safetensors`. If not: keep s2 and use the failures to choose
the next practice material. Repeat steps 2-6 as needed.

**Later:** fetch 2-3 more titles from DIFFERENT productions (not more episodes of one show) for judging
(vixsrc.to via the browser, user OK'd). At the very end: cleanup (rule 7).

### Useful commands
- Ear Check round vs a baseline, with forced scenes:
  `python training/make_round.py --candidate <new.safetensors> --baseline <old.safetensors> --labels "<old name>" "<new name>" --force film:start ...`
  (no --baseline = compare against the original Normal). Writes one offline HTML in `pc/logs/earcheck/<round>/`.
- Import pasted answers (`EARCHECK <round> [...]`): `python training/import_answers.py <file>`.
  Two taps = start and end of a music span. `training/add_pair_originals.py <round>` adds originals to an old round.
- Ideas the user liked earlier: ear answers as training targets; later a "judge" model of their preferences.
- Finally the cleanup (rule 7).

### How to check / resume training
- Progress: `tail pc/logs/train-audio/runs/s2/log.txt` ("judging films: ..." lines every 250 steps).
- It saves `last.pt` every 50 steps and resumes automatically when restarted with the same command.
- If the PC restarted (Windows Update did this once at 2:23 am), just run `bash pc/logs/train-audio/run-s2.sh`
  again (from Git Bash, in the background).
- `--no-ckpt` (faster) does NOT fit in 8 GB: don't use it.

## 5. Gotchas on this PC

- Windows; Git Bash and PowerShell both available. Console is cp1252: set `PYTHONIOENCODING=utf-8`.
- A wrapper's `bash` can outlive being stopped and start a duplicate run: check processes
  (`Get-CimInstance Win32_Process | ? { $_.CommandLine -match 'train_student' }`) before restarting.
- SAM teacher (`pc/training/sam_worker.py`, own venv in `pc/logs/train-audio/teachers/sam/venv`) must load
  with `mmap=True` and `HF_HUB_OFFLINE=1` (already in code) or it runs out of memory / hangs on the internet.
- Don't `pip install` into the global Python carelessly (it once broke the user's other tools); use venvs.
- Ear Check page features (seek bar, « 3 s, notes, original clip on tap clips AND A/B pairs, speed 1×/1.5×/2×, ← Previous, copy-to-clipboard) live in
  `pc/muteharam_pc/earcheck_app.html`; `training/make_offline_page.py` makes the offline single file.

## 6. Git

Committed and pushed up to commit 7e23adc (2026-12-05). NOT committed yet (on this PC only): the speed button +
originals on A/B pairs (`pc/muteharam_pc/earcheck_app.html`), `--baseline/--labels/--force` + pair originals in
`pc/training/make_round.py`, `pc/training/add_pair_originals.py`, version names in `summarize_round.py`, and
this handoff. Commit/push only when the user asks. Models, film sound and training data are never in git
(pc/logs/, pc/models/ are ignored) — they exist only on this PC.

## 7. Things that only Claude had (now written here)

- **Getting the user files on their phone:** Claude sent files (e.g. the Ear Check .html, ~20 MB) straight to
  the user's phone. Codex can't: ask the user how they want to receive it (e.g. a cloud folder they choose).
  Don't upload their files anywhere without asking.
- **Fetching more film sound:** Claude used its own browser to open `vixsrc.to/tv/<tmdb>/<season>/<episode>` or
  `/movie/<tmdb>` and read the AUDIO-only stream link from the embedded player's network requests (links
  expire; get fresh ones). Sound only, never the picture. popcornmovies.st shows a Cloudflare check: don't
  use or bypass it. Ask the user before fetching new titles. List of what was fetched: `pc/logs/train-audio/links.txt`.
- **Claude's notes about the user** (copied here so nothing is lost): beginner, wants plain language and exact
  commands; uses the "Normal" mode because "Auto" sounded muffled; trusts ears over detector numbers; devices:
  Windows PC (GTX 1070), Pixel 9 Pro, Galaxy Tab S7 FE (watches mostly on the tablet, sound cleaned by the PC).
- **The scene-covering feature** (`pc/muteharam_pc/scenes.py`, Ollama + CLIP + NudeNet) is separate from this
  work; its rule: never save/show/look at frames, numbers only.
- **Shell quirks seen by Claude:** in Git Bash heredocs, `\n` inside generated Python can turn into real
  newlines (write files with an editor tool instead); mpv is a GUI program (use `--log-file=` with a Windows
  path); long `sleep` loops are better run in the background.
