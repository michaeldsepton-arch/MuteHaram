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

Everything is committed and pushed (latest: commit 5cbe136, 2026-12-05). Commit/push only when the user asks.
Models, film sound and training data are never in git (pc/logs/, pc/models/ are ignored) — they exist only on
this PC, so the work must be done on this PC.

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

## Step 1 stutter investigation (Codex)
On s2, compared adjacent window predictions around m545611 5700 s with joins at 5700/5706/5712 and shifted to 5702/5708/5714. At 5706 the sample jump was 0.0142 versus 0.0030 in the input, and 50 ms overlap predictions differed by RMS 0.00775. Other joins also differed. Numbers alone cannot identify the reported stutter or prove it moves with the seam. No crossfade or playback changes made.

## Restore point
Before Step 2, Codex saved and integrity-checked C:/Users/Acer/Documents/Translation_Files/MuteHaram-restore-20261205-224159.zip. It includes project files, Normal and active s2 weights, s1/s2 checkpoints and Ear Check answers and secrets. Film audio, teacher data, and generated training pieces are not in the archive. Preserve this restore point until the user authorizes cleanup.

## Step 2 completed 2026-12-05
The user reviewed 20 six-second pieces: 13 confirmed music-only, 6 rejected, 1 unsure. Answers and verified-music.json / excluded-music.json are in pc/logs/earcheck/music-only-review-20261205/. train_student.py now has opt-in --s3-recipe, with 60/20/15/5 sampling, faint and fading music, a bounded overlap loss and bounded silence loss, verified music and rejection lists, optional bad-teacher exclusions, checkpoint recipe/data safeguards, and whole-update retry after GPU memory failure. Existing defaults remain available. CPU synthetic loss, sample filtering, real-piece sampling, and a tiny CPU toy run passed before the s3 run. The talking selection is based on the existing detector-selected 6-second pieces and an energy heuristic, not exact word timestamps. Training-only singing examples are not explicitly identified. Current 13 confirmed music pieces are few; the next blind Ear Check must check generalization. Step 3 is complete. Use --s3-recipe --init logs/train-audio/runs/s2/best.safetensors --verified-music logs/earcheck/music-only-review-20261205/verified-music.json --excluded-music logs/earcheck/music-only-review-20261205/excluded-music.json --run s3 --updates 500 --eval-every 250, with a keep-going wrapper and polite GPU sharing. Restore point is in Translation_Files as recorded above.

## Step 3 completed 2026-12-06 01:18
s3 finished all 500 updates successfully. Starting s2: blend 9.66, clean 49.4, crisp 0.023, voice 16.93, voice lost 0.112. s3 step250: 8.91, 50.4, 0.017, 17.00, 0.094. Step500: 9.09, 50.3, 0.014, 17.02, 0.094. Scores guide clip selection; ears decide. runs/s3/best.safetensors equals step500; step250 and step500 and last.pt are present. App trial file still matches s2. Step 4 is complete.

## Step 4 completed 2026-12-06
New scripts: pc/training/make_varied_round.py and summarize_varied_round.py. They leave the old builder intact. Builder plans 6 fresh held-out A/B pairs, 2 known held-out trouble spots, and 18 distinct single clips (12 probable speech/music including 2 lower music-score explorations, 3 likely music-only, 3 likely music-free). Singles are balanced by model/category/split. The source detector only suggests categories and cannot guarantee speech overlaps music or identify singing. Prior source/timestamp scenes and indexed music-review pieces are avoided within 90 seconds except deliberate regressions; old report-only IDs cannot be mapped to titles. Summary separates fresh held-out, regression, and training feedback, and warns singles are unpaired. CPU tests covered selection, balance, window alignment, synthetic encoding, mock round output and summary; a real round has not been built. Step 5 is next, only after the user's OK. It must turn answers into labels without training on held-out decisions. Before Step 6, build a real round from pc with: python training/make_varied_round.py --baseline logs/train-audio/runs/s2/best.safetensors --candidate logs/train-audio/runs/s3/best.safetensors --labels s2 s3. The builder works offline, uses GPU politely, and may need retries if it cannot find enough candidates. Ears decide.

## Step 5 completed 2026-12-06
training/label_earcheck.py records original taps, half-second tap windows, supported two-tap spans, flags, model/scene/time, picks and verbatim notes. Ambiguous notes and preferred outputs go to review, never automatically become clean targets. It produces focus_voice from nearby detector-selected clean voice pieces after a voice-dull flag, focus_music only from listener-confirmed music pieces overlapping marked intervals, and optional teacher exclusions only when the strict_voicesafe teacher itself was judged faulty. training/train_student.py accepts --focus-feedback with --s3-recipe and rejects held-out titles and unavailable pieces. A focus checkpoint records its selection signature; runs without feedback preserve prior sampling. Five older comparison rounds produced 150 records at logs/train-audio/feedback/earcheck-through-20261205.json, with zero eligible focus pieces because film scenes were held out and report IDs could not be mapped to source films. Music-review confirmations remain separate. Tests used synthetic scenarios, real prior answers, actual piece banks and a small CPU toy model; no model was trained or swapped. Next is Step 6 only after user OK: make and deliver the new s3-vs-s2 Ear Check, then wait for answers. After importing answers, run label_earcheck.py with the round name and verified music manifest, then summarize_varied_round.py. Nearby voice pieces are approximations, and tap-based focus only exists when a confirmed music piece matches.

## Step 6 Ear Check ready 2026-12-06
User approved Step 6. Built logs/earcheck/round-20261206-s3-varied-01/ear-check-round-20261206-s3-varied-01.html (14.8 MB), blind s3 best vs s2 best. There are 8 A/B pairs and 18 distinct singles across 26 moments from 12 titles/episodes, 16 held-out decision moments and 10 training feedback moments. Two held-out pairs are known regression spots. Sixteen candidates met both music and voice thresholds and two were exploratory; three each are likely music-only and music-free. Source categories are detector guesses, including whether a song with singing appears. Verified 60 encoded audio files, page script syntax, all originals, balanced single assignments, and 90-second history spacing except intentional regressions. Ask user how they want the page on their phone, wait for pasted EAR answers, import with training/import_answers.py, summarize with training/summarize_varied_round.py, and generate training feedback labels only from non-held-out scenes. User ears decide the outcome.

## Step 6 Ear Check answers received 2026-12-06
Round round-20261206-s3-varied-01: all 26 answered, saved in answers.jsonl. Fresh held-out A/B: s2 1, s3 0, same 5. Two known trouble spots: s3 1, same 1. Singles use different scenes and their tap totals are not paired. p06 s3 had a dull transition around 6 s, s2 less so. p07 (I love you) s3 slightly preferred but both dull with abrupt change. p02 both dull. p08 faint music in both then cut to silence. t04 s2 removed sound effects in a mostly music-free training scene; t05 s2 voice slightly dull. Several supposed music scenes had no music by user ear. Feedback labels saved at pc/logs/train-audio/feedback/round-20261206-s3-varied-01.json: 10 feedback scenes but 0 matched focus pieces. Notes need human review, including unflagged p06/p07/t04/t05. Results do not establish s3 as winner; active trial remains s2. Await user decision before next step.

## Six-second transition investigation 2026-12-06
User approved investigation after Ear Check. Recreated the original padded 10-second clip windows in memory for p06 ys-s1e8 2040 and p07 m545611 2580, with both s2 and s3; compared joins at 6 seconds and shifted to 8 seconds. At p06 the output sample jump at 6 s was 0.00903 s2 / 0.00988 s3 vs 0.00124 in input; overlapping predictions differed across 200 ms (RMS 0.00697 s2 / 0.00806 s3). At shifted 8 s, jumps were 0.00150 / 0.00770 vs input 0.00341. p07 adjacent predictions also differed; the user did not specify its exact transition time. These measurements show the joins can cause discontinuities but cannot establish which caused the audible dullness or whether the sound defect moves. No crossfade was implemented and no sound played. Next, a blind listening test comparing identical s2 or s3 with hard joins vs short aligned crossfades is needed before changing playback; include true surrounding context and test seeking.

## Blind crossfade check ready
User approved a blind transition test. Created pc/logs/earcheck/crossfade-check-20261206/ear-check-crossfade-check-20261206.html, six blind A/B pairs of three scenes with s2 and s3, each pair comparing the same model with a hard join vs a 200 ms aligned crossfade at 6 seconds. Audio includes real surrounding context. Verified six pairs and 18 embedded audio files. User should choose the smoother transition and note voice/music damage, then paste answers. Production playback is unchanged. Import and summarize answers; per-pair model identity is in secret.json. Ask how the user wants the page on their phone.

## Crossfade results 2026-12-06
User answered crossfade-check-20261206: all 6 pairs same. p02 (s2 I-love-you scene) both dull at six seconds; p05 (s3 same scene) both nearly silent and lost voices after six seconds, unlike previous round. Answers saved. Checked decoded outputs: earlier varied-round s3 p07b RMS in seconds 6-7/7-8/8-9 was 0.06097/0.06731/0.11563; crossfade-check hard s3 p05a was 0.00303/0.00097/0.00060, while its original was 0.09325/0.08191/0.11772. Earlier round zero-padded the isolated 10-second clip while crossfade check supplied actual preceding/following audio; model window context changed, so this is a likely cause, not proven. The crossfade was only 200 ms and did not fix the near-silence. Both scene starts align to the engine 6-second grid, but validate actual playback settings separately. Do not deploy crossfade on these results. Discuss correcting Ear Check to use real surrounding context, further voice-loss investigation and rechecking s2/s3 with the user before implementation.

## Context-aware Ear Check 2026-12-06
User approved fixing the builder and comparing again. training/make_varied_round.py now reads real surrounding audio and cleans using the engine's global six-second block grid; a backup is C:/Users/Acer/Documents/Translation_Files/make_varied_before_context.py. CPU synthetic tests covered file boundaries and arbitrary offsets. On the I-love-you s3 scene its output matches the previous real-context hard-join test after accounting for MP3 encoder delay (~25 ms). Created pc/logs/earcheck/round-20261206-context-01/ear-check-round-20261206-context-01.html: 8 A/B pairs, 18 singles, 26 moments, 12 titles or episodes; includes I-love-you. All 60 audio files and blind assignments checked. Await user answers, import, summarize with summarize_varied_round.py and generate feedback labels. Categories remain detector guesses. User ears decide whether to change the app; s2 remains active.

## Context-aware round answers 2026-12-06
round-20261206-context-01: all 26 answered, saved. Fresh held-out A/B: s2 1, s3 0, same 5. Two regressions: s2 1, same 1. I-love-you p07: s3 removed wanted sound; s2 kept it but was dull and hard to hear. p03 both dull with faint music in note; p02 lots of music in both; p06 faint music both, no taps. t13 and t16 faint music in notes with no taps. Four originals noted no music (t01/t02/t05/t14). Singles are different scenes, not paired. Labels saved at pc/logs/train-audio/feedback/round-20261206-context-01.json: 10 feedback scenes, zero matched focus pieces; notes must be read manually. User ears favor keeping s2 over s3; no model change. Await user decision on next step.

## Targeted scene investigation 2026-12-06
With user approval, ran s2/s3 and original Normal on held-out m545611 2580 and ys-s1e8 2370 using real-context player-grid windows, GPU capped and polite. No outputs saved. I-love-you seconds 6-10 input RMS ~0.0963, s2 ~0.0119, s3 ~0.0008, original Normal ~0.0470. User heard s3 lose wanted voice and s2 retain it but dull. In music-leak scene seconds 3-6 input ~0.1720, s2 ~0.118, s3 ~0.165, Normal ~0.171; user heard lots of music in both. RMS is total sound and cannot separate voice from music, so these values only localize behavior. Both scenes are held out and must remain out of training. The 200 ms crossfade test was six ties; the discontinuity can extend for seconds. No training or model swap. Next decision should be discussed with user, including considering a blind comparison against original Normal on these and fresh scenes, then targeted known-answer practice if warranted.

## s2 vs original Normal Ear Check ready
User approved the comparison. Created pc/logs/earcheck/round-20261206-s2-normal-context/ear-check-round-20261206-s2-normal-context.html using the real-context builder, with s2 baseline and original Normal candidate. Original music-network weights were extracted from the installed Normal model to pc/logs/train-audio/runs/original-normal.safetensors and checked tensor-for-tensor. Eight blind A/B pairs plus 18 single clips, 26 scenes from 12 titles or episodes. The two deliberate regression pairs are m545611 2580 (I love you) and ys-s1e8 2370 (lots of music), the rest are newly selected. Checked all 60 audio files, unique scene assignments, labels, and single balance. Await user answers; import with training/import_answers.py and summarize using training/summarize_varied_round.py. User ears decide; do not swap model based on numbers.

## s2 vs original Normal results, 2026-12-06
All 26 answers imported and labeled. Fresh blind pairs: s2 2, Normal 1, same 3. Both known trouble spots tied poorly (I-love-you: both dull; ys-s1e8 2370: strong music both). s2 lost a spoken line on training-title t01 and leaked faint music on held-out t13; Normal left a rhythm on t15 and faint music on confirmed music-only t16 (both held out). Note-only failures matter. Ten training-feedback scenes, zero matching focus pieces. s2 remains active. Proposed next step, pending user OK: CPU-only inventory of verified speech/effects, isolated singing and varied instrument material before separate known-answer pilots from s2, with fresh film listening and rollback after each. No new training started.


## Hybrid training plan and source review (2026-12-06)
User approved isolated lessons (solo singing/instruments and wanted speech/effects), then the same sources mixed with known answers, then blind real-film checks with rollback. User welcomes outside sources and wants routine work to continue without repeated chat OKs. Ears still decide model swaps. Local trainer inventory across 15 eligible sources: 1,952 detector-selected clean clips (1,521 likely speech) and 1,186 likely music clips before exclusions. Earlier review verified 13 music-only clips, without singer/instrument labels. Built and verified logs/earcheck/hybrid-source-review-20261206/ear-check-hybrid-source-review-20261206.html (30 original 6 s clips, two per training source, 90 s spacing from mapped history, no held-out titles). Import forthcoming notes as source labels; blank/ambiguous feedback is unverified. Ear Check playback controls are unchanged. External candidates identified: vocadito v3 (Zenodo 5578807, 58.5 MB solo singing, CC BY 4.0) and Philharmonia instrument samples. No external audio downloaded in this inventory; s2 remains active. Next: use listener labels and licensed outside examples to build isolated and matched practice; split sources before making mixtures.


## Hybrid source labels and practice pack, 2026-12-06
All 30 answers imported under pc/logs/earcheck/hybrid-source-review-20261206. See logs/train-audio/hybrid-pilot/lessons-v1/listener-labels.json (paths below relative to pc). Six clips described only music, ten only wanted sound, twelve were mixed, two uncertain (t15/t17). Keep t02/t06 out of clean targets; t08/t14/t18/t25 out of silence targets. Never treat original-source taps as model scores. No mixed or uncertain clip was used as an exact target.
CPU-built hybrid-pilot/lessons-v1 under logs/train-audio: lessons.json + shared six-second float32 mono arrays. Contains 13 prior confirmed music clips, reviewed pure sources, 40 vocadito tracks (published MD5 checked; CC BY 4.0; 29 singer IDs), and 24 VSCO CC0 note/pattern examples from eight instruments (three files each at pinned git revision; URLs, checksums and credits in manifests). Split by source before mixing. 338 practice rows (8 keep-only, 66 music-only, 264 matched) and 87 separate checks (2,17,68). Sources do not overlap between the new sets by group or exact audio hash; previous s2 had seen film material, so keep original blind decision titles separate. CPU verification reloaded every array and reconstructed all 425 known targets. Scripts prepare_hybrid_lessons.py and fetch_hybrid_instruments.py are under Translation_Files. s2 is active; no model trained in preparing these files. Next is an opt-in short singing pilot from a separate s2 copy (isolated, then matched), followed by blind listening. Eight unique wanted training recordings is a pilot-scale limitation. Check watching status before taking the GPU.


## Singing pilot started 2026-12-06
User confirmed PC available. New opt-in training/train_singing_pilot.py starts from the s2 checkpoint verified against app weights (SHA256 4f755b3caba1a4ca74ab31384dca4c3b79794f90fd3e9ddd95f427980e539a7d). Output logs/train-audio/runs/hybrid-singing-01, with atomic last.pt every 25 updates. First 50 updates pair isolated singing and protected examples; 200 more introduce known-answer mixes. Two 3-second crops per update, peak LR 8e-6, GPU cap 35%, PAUSE/2.5 GB free guard. Resume via python -B -u training/train_singing_pilot.py. App weights unchanged. Once complete compare step250 with s2 using training/make_singing_pilot_round.py (offline env); source review t02/t28 are feedback, controlled mixes are diagnostic, only held-out film scenes are blind decisions.

## Singing pilot complete and round ready, 2026-12-06
hybrid-singing-01 finished 250 updates, saved step50/125/250 plus last.pt; all 768 tensors finite and compatible with s2. Checks (median dB, higher better): s2 -> final keep 45.345 -> 43.604, solo singing 0.006 -> 0.032, singing mix 0.034 -> 0.533, other solo music 20.254 -> 14.314, other mix 0.380 -> 0.095. These suggest weak singing gains and regressions elsewhere, not an ear verdict. App trial SHA256 still matches s2.
Verified logs/earcheck/round-20261206-singing-pilot-01/ear-check-round-20261206-singing-pilot-01.html (12.3 MB). Ten pairs + twelve singles, 32 cleaned versions heard, 54 embedded files; twelve film/episode sources plus two controlled examples from reserved singers. Film context uses real surrounding sound and player grid. Source review t02/t28 deliberately repeat for singing feedback; held-out I-love-you and strong-leak spots repeat for regression checks. Two practice examples are diagnostic only; ten film items are decision and ten feedback. CPU checks verified all durations, embedded bytes and JavaScript. Controlled speech context required full-stream resampling to exactly match the lesson reference. Await pasted EARCHECK answers. Import via training/import_answers.py; summarize notes and blind mappings in secret.json. summarize_varied_round.py omits diagnostic rows, so report those separately. User ears decide deployment. No training currently running.

## Singing pilot ear verdict, 2026-12-06
Imported all 22 answers for round-20261206-singing-pilot-01, with manual review.json alongside answers. Overall pairs pilot 2 / s2 1 / same 7. Fresh film pairs s2 1 / pilot 0 / same 3; all four fresh pairs happened to come from m545611, a variety limitation to fix next. Both regressions tied. p09 I-love-you: pilot no dullness but clear music, s2 dull with remaining music. p02 training-title carriage/singing scene: pilot preferred, less dull, both leak. p03 held-back constructed speech+singer: pilot preferred, singing fainter but remains. p10 reserved solo singer: neither removed singing. p04 original now described as no music, conflicting with earlier quiet-singing label; leave source unresolved. Notes without taps counted manually; singles are unmatched.
s2 stays active. Exact pilot draw audit: 248 mixed-singing, 100 keep-alone, 100 solo-singing, 52 mixed-other crops. No pure instrumental rehearsal during this singing pilot. Standalone singing loss and update strength need diagnosis before a longer run; bounded silence loss is on a different scale from the composite speech losses. Next trial should retain instrumental lessons to catch forgetting and broaden wanted sources. No additional training started after these answers.

## Singing pilot 2 started 2026-12-06
User approved continuing. New training/train_singing_pilot2.py starts fresh from s2, writes hybrid-singing-02. Still 250 updates (50 isolated then 200 mixed), two 3 s crops/update; peak LR 2e-5. Solo penalty now 4*log1p(residual/input energy), compared with previous ratio/(1+ratio). CPU derivative checks confirm stronger correction without dividing by silent targets. Cause of previous weak singing learning remains unproven. Rehearses instrumental solo/mixed, wanted sounds and singing throughout mixed phase. GPU cap/pause/checkpoints/resume lock preserved. Round builder training/make_singing_pilot_round2.py forces two fresh pairs per held-out title to fix prior variety imbalance. Wait for completion and listen before any app deployment.

## Singing pilot 2 completed; listening ready
hybrid-singing-02 completed 250/250 updates. All 768 tensors compatible and finite, last.pt step250 verified. Baseline -> final check medians (dB): keep 45.345 -> 44.036; solo singing 0.006 -> 7.938; mixed singing 0.034 -> 2.198; solo other music 20.254 -> 13.136; mixed other 0.380 -> 0.114. Stronger singing learning with regression on other music; ears must judge.
Verified logs/earcheck/round-20261206-singing-pilot-02/ear-check-round-20261206-singing-pilot-02.html (12.3 MB): ten pairs, twelve singles, 54 embedded MP3s, 15 film/episode sources plus two diagnostics. Initial selection exhausted fresh dialogue in ys-s1e8. Fresh pairs instead span m545611, t292741-s1e1, t292741-s1e5, m1078605; last three are feedback and s2 saw those titles before. This corrects the earlier intended two-per-held-title plan. Seven decision items, thirteen feedback, two diagnostics. No model swap. Await pasted answers, import and summarize with secret.json and notes; report diagnostics separately. No GPU work running after round completion.

## Singing pilot 2 listening results, 2026-12-06
Imported 22/22 answers and wrote round review.json. Overall pilot 3 / s2 2 / same 5; both diagnostic singing pairs favor pilot, but singing remains (solo p09 dulled rather than removed). Film-only pairs pilot 1 / s2 2 / same 5. Carriage p03 pilot less dull, both leak; p04 and held-out strong-leak p06 favor s2 slightly, both poor. I-love-you p05 same: pilot sounds like original, s2 dull plus music. p08 again no music heard; remove it from confirmed-singing tests. t09 pilot music-only leak, t05 s2 full removal; unmatched singles cannot compare models. All taps empty, notes explicitly report leaks. s2 remains active; no new training.
Next direction: broaden wanted speech/effects beyond eight training clips, strengthen varied instrumental rehearsal alongside solo and mixed singing. More updates alone not established as the solution. Need new judging productions because reserved episode is exhausted. Continue to keep held-out failures outside training and never use a leaking preferred output as a clean target.

## Expanded outside source bank ready, 2026-12-06
User authorized expanding wanted speech/effects and instrumental material. CPU-only preparation completed. logs/train-audio/hybrid-pilot/expanded-candidates-v1/manifest.json records 344 six-second float32 mono candidates: 240 speech excerpts from 40 LibriSpeech test-clean speakers, 64 passages from eight Kevin MacLeod instrumental tracks, 40 ESC-10 effects. Speech archive published MD5 verified. ESC sources pinned to repository revision, audio hashes and contributor credits saved; music catalog metadata, URLs, hashes and CC BY 4.0 credits saved under sources/expanded. LibriSpeech is 16 kHz read speech resampled to 44.1 kHz and uses a custom speaker split, not standard benchmark scores. Music all from one composer is a limitation.
Candidate split before mixing: train 192 speech/48 instrumental/29 effects; check 48/16/11, disjoint speaker/track/original-effect recording groups. Candidates remain unreviewed; no new exact training targets or model training yet. Scripts fetch_expanded_sources.py and prepare_expanded_review.py in Translation_Files. An unnecessary second speech download was stopped and its redundant partial file removed after rechecking the complete archive.
Verified logs/earcheck/expanded-source-review-20261206/ear-check-expanded-source-review-20261206.html (~4.2 MB including full credits): 30 originals (8 speech, 8 music, 14 effects). No sound played. All array hashes, embedded audio and JavaScript checked. Await listener notes about all sounds present. Do not assume source class alone guarantees no music/effects. After import label reviewed excerpts and combine accepted sources with prior verified film material for next balanced trial. Fresh film judging productions still need sourcing; original reserved episode exhausted.

## Expanded review imported and lessons-v2 prepared, 2026-12-06
Imported all 30 source answers. Seven reviewed instrumental excerpts accepted as removal sources; eight speech and fourteen effect excerpts accepted as wanted audio. t19 is a passage from Long note One but listener called it an unidentified effect, so unresolved/excluded. Source metadata disagreements (e.g. airplane vs helicopter, garage-like sound vs water) do not justify overriding listener; all wanted audible sounds are preserved. Do not extend excerpt confirmation to whole tracks or all corpus clips.
CPU-built and verified logs/train-audio/hybrid-pilot/lessons-v2 from prior pack plus the 29 accepted outside excerpts. Practice: 24 distinct wanted sources (was eight), 71 removal sources; check: eight wanted, 19 removal. Rows: train 24 keep-only/71 music-only/192 matched; check 8/19/64. Every wanted source has singing and instrumental mix lessons at -24/-12/0/+6 dB. Preserved source groups and exact audio hash separation. Exact target reconstruction, finite/shape and clipping checks passed. The check caught MP3 decoder peaks above unity; gain scaling for solo lessons now preserves headroom. Expanded review labels at lessons-v2/listener-labels.json. Other outside excerpts remain candidates, including the 232 unheard speech clips. No model training in this step. Source preparation script prepare_reviewed_expanded_lessons.py under Translation_Files. s2 active. Next is a balanced short trial using lessons-v2 and more instrumental mixture rehearsal, with existing GPU cap/checkpoints and ear-based release. Fresh judging film productions still pending.

## Overnight work authorized; RAM limits prevented training, 2026-12-06 evening
User asked for as much work as possible while sleeping, with another program using resources. Prepared training/train_balanced_night.py (s2 -> runs/hybrid-balanced-night-01, lessons-v2, 250 updates, LR1e-5, more instrumental mixing) and make_balanced_night_round.py. Limits: 25% PyTorch GPU memory, two CPU threads, below-normal Windows priority, 3 s rest per update, 0.5 s between heavy operations; wait below 4 GB available system RAM or 3.5 GB GPU memory, or PAUSE. Stop after 30 min continuous resource wait or three CUDA OOMs. Checkpoints each 25, separate files at 50/125/250. Resource preflight runs before importing NumPy/PyTorch. Low-RAM and low-GPU guard tests passed using stubs. Initial Windows HANDLE priority check corrected before any model update.
Actual available RAM fell to ~1.4 GB after the test Python process exited, while GPU had ~6.7 GB free. No training was started under those conditions; no GPU training process remains. CPU-only syntax/resource checks and round preparation completed. App stays s2. Recheck real system RAM before further work; do not kill user's other program. Prior GPU-sharing consent is for this cautious run.
Created and integrity-checked C:/Users/Acer/Documents/Translation_Files/MuteHaram-progress-20261207-pre-night.zip with updated scripts, handoff snapshot, trial checkpoints and listening/source JSON. This complements original restore zip; no raw audio or practice arrays in this archive. Preserve both restore points. Next eligible run: from pc with offline env, python -B -u training/train_balanced_night.py, then python -B -u training/make_balanced_night_round.py. No app swap until user listening.

## Balanced limited trial resumed 2026-12-07
User asked to continue. Initial lightweight check found ~8.1 GB free RAM, ~7.4 GB free GPU, no PAUSE. Started python -B -u training/train_balanced_night.py with offline environment and OMP/MKL threads=2. Output hybrid-balanced-night-01. Existing cap 25%, two torch CPU threads, below-normal priority, RAM/GPU pause thresholds and delays retained. Monitor through completion; then build/verify make_balanced_night_round.py. App s2 unchanged.

## Balanced limited trial complete, 2026-12-07
hybrid-balanced-night-01 finished 250 updates without resource waits/OOM messages, under reduced settings. All 768 tensors in step50/125/250 finite and compatible; last.pt CRC verified. App SHA256 matches s2. Baseline -> final medians (dB): keep 46.788 -> 44.774, solo other music 32.780 -> 15.982, solo singing .006 -> .051, mixed singing .036 -> .135, mixed other 7.322 -> 7.368. These are this expanded check set, not directly comparable to previous pack medians. Weak gains and instrumental-alone regression; no deployment.
Verified logs/earcheck/round-20261207-balanced-night-01/ear-check-round-20261207-balanced-night-01.html (~13.1 MB with credits): 11 blind pairs + 12 singles (34 cleaned versions), 57 embedded MP3s; 16 film/episode titles, 6 decision items, 14 feedback, 3 diagnostics. Added reserved ticking-clock-under-music synthetic diagnostic; explicitly bounded to six seconds with silence outside, source credits included. Real film clips use player grid and actual surroundings. One reserved music-only control exhausted; fresh training-title control used and marked selection_note. Quiet t292741-s1e6 1860 now a reviewed music-free control. Existing trouble spots intentionally repeated; fresh pairs spread across m545611, t292741-s1e4, t292741-s1e5, m1419406. No fresh judging production added; all film sources pre-exist. Page bytes, durations and JavaScript verified. Await answers and report diagnostics separately; use notes even without taps. GPU jobs have exited.

## 2026-12-18 (Claude): silent film, stuck notice, scene checker off
- A film went fully silent: the graphics card filled (cleaning + Ollama scene model) and the cleaning process got a
  lasting "CUDA error: out of memory"; every later block was silent until the film was restarted.
  `engine.py` `_tiger` now frees memory and retries, then tries the lighter mono way (helps a plain full card, not a broken
  CUDA context). Self-recovery from a broken context: the user said "not now".
- Tablet player: the "Waiting for the PC" panel never went away after a pause; now hidden when the PC answers or play resumes
  (`waitingShown` in `player/.../MainActivity.kt`). Needs a CI build + install on the tablet.
- The user does not use the scene checker any more: `pc/settings.json` has `"scenes": false`. Leave Ollama itself running:
  the user's Translation_Files tools use it.
- None of this is committed yet.
- Later the same night: the restart loop was (a) captions read during extraction failing mid-film (fixed, pushed 66cc8ea),
  then (b) the film site's signed links (key URL `bp=` expiry) running out ~1 h after the page was opened -> 403.
  The PC must not get around the signing: the user reloads the page and sends again. The tablet now says so plainly
  (`siteLinkExpired` in MainActivity.kt; not pushed yet when written).
- Root cause of the mid-film restarts: the site (vidpop) gives the H.264 SPS/PPS only in piece 0. The PC now passes the
  picture through (`pc/muteharam_pc/picture_proxy.py`, `/pic/...` on port 47804) and adds SPS/PPS to each piece, only
  when piece 1 lacks it. The tablet plays `doc["video"]` = "/pic/index.m3u8" from the PC.
- Tablet "Update app" button (Settings): newest GitHub release build-N `player-debug.apk`, installed with PackageInstaller.
  Needs every build signed with one key: GitHub secrets PLAYER_KEYSTORE_B64 + PLAYER_KEYSTORE_PASSWORD (key kept on the PC
  in C:\Users\Acer\Documents\MuteHaram-signing, outside git). Without them builds get a throw-away key.
