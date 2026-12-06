# Handoff for Codex (or any assistant taking over)

**Last updated:** 2026-12-05 ~20:00 by Claude. Updated when something important changes, not every step.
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
- **Right now the trial file exists** = model "s1" (see below), installed 2026-12-05 at the user's request as a
  temporary Normal. Delete that file (and restart MuteHaram) to go back to the original Normal.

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
- **Run s2 (voice protection), in progress** — started from s1, 1500 steps:
  `python -u training/train_student.py --run s2 --init logs/train-audio/runs/s1/best.safetensors --p-voice 0.35 --p-clean 0.15 --voice-w 2 --updates 1500`
  (keep-going wrapper: `pc/logs/train-audio/run-s2.sh`; log: `pc/logs/train-audio/runs/s2/log.txt`).
  Adds practice mixes with a known answer (music-free talking pieces + music-only pieces) and a penalty on
  voice that goes missing. Expected to finish ~21:50 on 2026-12-05. A copy of the model is kept at every
  score check (`runs/s2/stepNNN.safetensors`); `best.safetensors` = best score.

Score checks so far (higher is better except "lost crispness" and "voice lost"):

| | closeness to blend | music-free untouched | lost crispness | voices kept | voice lost |
|---|---|---|---|---|---|
| Today's Normal | 4.1 | 52.3 | 0.027 | 7.9 | 0.337 |
| s1 (in app now) | 10.2 | 51.7 | 0.065 | 10.3 | 0.370 |
| s2 step 1000 | 9.7 | 49.4 | 0.023 | 10.3 | 0.140 |

### Next steps (in order)
1. When s2 finishes: report the final table. Build an Ear Check round **s2 best vs s1** (or vs Normal),
   weighted to scenes **with voices + music** (the user's complaint was lost voices):
   `python training/make_round.py --candidate <path to s2 best.safetensors>` (compares against real Normal;
   to compare against s1 you'd need a small change — make_round loads `load_network` as "old").
   It writes `pc/logs/earcheck/<round>/ear-check-<round>.html` (one offline file, clips inside, with the
   original-with-music under each tap clip). Send that file to the user.
2. The user pastes back text starting `EARCHECK <round> [...]`. Save it to a file and run
   `python training/import_answers.py <file>` (prints the summary per version, notes, per-moment table).
   Their tap style: two taps = start and end of a music span.
3. If s2 wins by ear: `copy pc\logs\train-audio\runs\s2\best.safetensors pc\models\trial-music.safetensors`
   (user restarts MuteHaram). Making it permanent (replacing Normal's weights) is a later decision.
4. Ideas the user liked for later: more ear rounds where their picks/taps become training targets; later a
   small "judge" model trained on their preferences.
5. Finally the cleanup (rule 7).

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
- Ear Check page features (seek bar, « 3 s, notes, original clip, ← Previous, copy-to-clipboard) live in
  `pc/muteharam_pc/earcheck_app.html`; `training/make_offline_page.py` makes the offline single file.

## 6. Not committed yet (working tree)

New/changed, all part of the training + Ear Check work: `pc/training/*` (build_targets, import_answers,
make_offline_page, make_teacher_round, sam_worker, setup_teachers, teachers, train_student; edits to
make_round, summarize_round, train_normal), `pc/muteharam_pc/earcheck.py`, `earcheck_app.html`,
`model.py`, `engine.py`, `live_server.py` (trial-model swap), this file and `AGENTS.md`.
Commit only when the user asks.
