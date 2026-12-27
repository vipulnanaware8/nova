# NOVA — Project Log

Running record of everything done on this project, newest session last.
**Every session must read this first and add an entry before finishing** (see `CLAUDE.md`).

- Spec / scope / decisions: [README.md](../README.md) (SRS v0.3, §6 roadmap, §8–9 owner decisions)
- How to install, run and link accounts: [SETUP.md](SETUP.md)

---

## Current status (keep this section up to date)

| Area | State |
|---|---|
| Phase 1 — desktop core, voice, agents, safety, sync server | Built, tested |
| Phase 2 — Claude/Gemini, reminders, memory, clipboard, alerts, Google, Microsoft, Expo phone app | Built, tested (accounts not yet linked by owner) |
| Phase 3 — screen vision, computer-use, WhatsApp/Telegram, smart home, meetings, MCP, phone link + Kotlin module | Built; Kotlin compiles (EAS APKs since 2026-10-12) |
| Phase 4 — automations, offline mode, interpreter, Play Store setup | Built, tested; offline model `qwen2.5:3b` downloaded (2026-10-13) |
| Phase 5 / 6 (competitive features, README §9) | **All done (2026-10-12):** barge-in, task board, teach-by-demo, self-learning, journal, web dashboard, Voice ID/guest, smart routing + cost cap, knowledge graph, personality/voice/name, family profiles + kids mode, skills marketplace (.nova files), developer API + SDK, handoff via dashboard conversation |
| Login (2026-10-14) | Firebase project `nova-assistant-1014430`: Google, email/password, phone OTP on PC (/login), phone, website. Microsoft not set up (needs Azure app) |
| Phone app | Standalone assistant, no Gemini key needed (Firebase AI Logic); installed on the Samsung A56 |
| Website (2026-10-15) | **https://nova-assistant-1014430.web.app**: ChatGPT-like web app (`web/public/index.html`, deploy `tools\deploy_web.py`) |
| Hermes features (2026-10-16) | Telegram bot (paired chat only), searchable past chats + auto memory, self-learned skills, one-time/recurring jobs delivered to Telegram |
| AI keys (2026-10-15) | Paste any key (14 providers, auto-detected); all saved keys kept, auto-switch on failure |
| JARVIS features (2026-10-20/23, PC only) | Face curtain (hide the screen when away, lift on your face), Guardian (PC health, internet, USB/startup/Defender, phone alerts), camera guard (welcome back, lock when away; intruder photo needs face set-up, owner declined), HUD (full screen Ctrl+Alt+H + corner widget), British female butler persona, slow-AI fallback, briefing from real data, butler nudges, direct Tuya + Home Assistant control, webcam gestures |
| Skipped by owner | backup/restore, Windows installer, cross-device sync, call subtitles, Teams chat, Gemini web search |

**Live configuration on the owner's PC (2026-10-10):** provider = Gemini (`gemini-flash-lite-latest`), only a Gemini
key saved (no Anthropic key), instant commands on, **speech recognition = cloud (Gemini) with local Whisper
`small` fallback**, end-of-speech pause 0.7 s, Nova auto-starts via `Open Nova.bat`.

**Size (2026-10-10):** ~10,400 lines of application code (desktop Python 8,463 in 59 files, server 423,
phone TS 999, Kotlin 292, config/tools 187), ~1,240 lines of tests, ~1,050 lines of docs.

**Tests (2026-10-27):** `tools\check_all.py` all pass; desktop `326 passed` (`.venv\Scripts\python -m pytest tests`), server `12 passed`
(`cd server; ..\.venv\Scripts\python -m pytest tests`), mobile `npx tsc --noEmit` + `npx expo lint` clean.

### Pending / next steps
U. **Upgraded and installed on `E:\nova` (Session 9, branch `upgrade/2026-12`, committed and pushed 2026-12-27; D: copy untouched).** Left: owner
   tries the new look, double clap and webcam live; PC look on website + phone; new features (owner picks); merge the
   branch into `main`.
C. **Merge `upgrade/2026-12` into `main` only after Nova has run for a few days without a crash** (owner, 2026-12-27).
   The crash of 10:07 that day is explained and fixed (Session 9, last entry).
A. **Firebase App Check is now enforced** (calls without a token → 401), but the website sends no token → website AI
   probably fails. Fix: reCAPTCHA App Check in the website, or turn enforcement off in the Firebase console.
B. Next phone APK (Expo 58): needs Android platform 37 + build-tools 37 in `D:\AndroidBuild`; not built yet.
T. **The phone has never been tested.** `Desktop\Nova-phone-hud.apk` (61 MB) has the new chat features
   (streaming, markdown, chat list, message buttons) and the HUD look. The phone has never appeared in
   `adb devices`: Auto Blocker off → Developer options → USB debugging → Allow.
W2. **The website's HUD look is written but not deployed** — run `tools\deploy_web.py` once the owner agrees.
R. Owner to install **Rohos Face Logon free** (verified installer in the session scratchpad; signature valid,
   Defender clean) to unlock Windows by face, then test with Win+L before a reboot. Nova already stands aside for
   it at the lock screen. If it works, switch Nova to lock Windows as soon as the owner walks away.
F. Face unlock of Windows is **not possible** (no IR camera, no compiler, and a webcam has no liveness
   check) → owner chose the **face curtain** instead; the fingerprint stays the real unlock. Code ready, not yet
   seen live by the owner: walk away 90 s → screen hidden; come back → it lifts.
J. Owner decided **not** to set up face recognition (2026-10-20) → camera guard runs with "any face = owner":
   welcome back + lock when away work, intruder photos are off. Shortcut if they change their mind: tray ›
   Set up my face, or say "set up my face". Windows Hello Face isn't possible (no IR camera); fingerprint set up.
N. **Nova gets a new name before the public launch** (owner, 2026-12-27; name not chosen yet). Don't upload the current
   .aab: `com.nova.assistant` is permanent after the first upload. Owner wants to register the name as a trademark.
P. **Google Play**: .aab rebuilt 2026-10-23 (`Desktop\Nova-play-2026-10-23.aab`, play flavour and upload-key
   signature verified); listing text ready. Owner: Play developer account ($25 + ID) → Internal testing →
   upload the .aab → add App signing SHA-1/256 to Firebase + register App Check (store/play-console.md) → closed test
   with 12 testers for 14 days → production. Then enforce App Check (website needs reCAPTCHA first).
W. WhatsApp token is the 24-hour temporary one → permanent System-user token. Morning briefing shows placeholders
   when Google isn't linked → fix the prompt.
1. Owner: try the website and the phone app (log in with Google), tell how it feels.
0. C: freed to ~37.6 GB (2026-10-16); still optional: Docker 12 GB, Clipchamp 14 GB, Kali VM 15 GB.
0b. Build Hermes features for the website (Firestore) and phone (APK) - owner chose them 2026-10-16, not started.
1a. Owner: make a Telegram bot with @BotFather, paste the token in Accounts › Telegram bot, send it the
   6-digit code (never tried with a real bot yet).
1b. Owner: paste any AI key (Settings › AI keys › Connect). Verified live only with Gemini + a rejected Groq key;
   tool calling on OpenAI/Groq/NVIDIA/etc. not yet tried with a real key.
2. App Check (Play Integrity / reCAPTCHA) not enforced → anyone with the APK or website could use the Gemini quota.
3. Google Search grounding has **0 free quota** on the Firebase project (429) → web + phone answer without live
   search for now; enabling billing (Blaze) would turn it on. Phone OTP may also need Blaze.
4. Next phone APK must include ErrorBoundary + webSearch fallback (installed build 24bca9d1 has neither).
5. Microsoft login: needs an Azure app registration.
6. Link PC accounts (Google, Microsoft, Telegram, WhatsApp), Voice ID + family enrolment (SETUP.md).
7. Phone status-bar dot: notification channel shows importance LOW (2) on Samsung, not MIN.

---

## Environment facts (owner's PC)

- Windows 11, Python 3.13 (project venv `.venv`), Node 24, Java 26, Android Studio installed **without** SDK; no Rust.
- ~15.5 GB RAM but often < 1 GB free → local models and Whisper are slow; prefer light models.
- Internet is a phone hotspot and drops often → large downloads need retries.
- Ollama installed at `%LOCALAPPDATA%\Programs\Ollama` (has `phi3:mini`, which can't do tool calling).
- App data: `%APPDATA%\Nova\` (`settings.json`, `nova.db`, `nova.log`, `console.log`, `models\`, `secure\`).
- Keys: Windows Credential Manager (service "Nova"); OAuth tokens: DPAPI-encrypted files in `%APPDATA%\Nova\secure`.

## Architecture in one screen

```
Open Nova.bat → pythonw Nova.pyw → nova/__main__.py (supervisor, restarts on crash)
  └─ nova/app.py Controller (PySide6): tray, hotkeys, orb, chat/activity/automations/accounts/plugins/settings tabs
       ├─ nova/voice/   engine.py (Vosk wake word + VAD recording, continuous interpreter mode),
       │                stt.py (faster-whisper, shared instance), tts.py (Edge neural voices, sentence pipelining)
       ├─ nova/core/    assistant.py (orchestrator: permissions, kill switch, computer-use, offline fallback, instant commands)
       │                providers/ claude.py | gemini.py | ollama.py ; quick.py (instant commands); tools.py (registry)
       │                automations.py (engine), proactive.py (alerts), mcp_host.py, translate.py, storage.py, actionlog.py
       ├─ nova/agents/  system, files, web, media, memory, reminders, clipboard, google, microsoft, screen,
       │                messaging, smarthome, meetings, phone, automations, interpreter (≈85 tools)
       ├─ nova/accounts/ google_account, microsoft_account, telegram_account
       └─ nova/sync/    host.py (runs server/nova_sync inside the app on :8765), client.py (phone relay)
server/nova_sync  FastAPI: accounts (bcrypt/JWT), devices, WebSocket relay + offline queue, /files, /sync
mobile/           Expo SDK 57 app + local Kotlin module modules/nova-phone; app.config.js flavors (full / play)
store/            Play Store listing, privacy policy, Data safety answers, release checklist, graphics
tools/make_icons.py  regenerates app icons + store graphics
```

---

## Session 1 — 2026-10-08 → 2026-10-09 (one long session)

### Planning
- Wrote SRS in README.md. Owner chose features through several rounds of multiple-choice questions
  (core agents, extended agents, Android in parallel, Claude as brain, offline, Voice ID, orb, 4 languages,
  then a "Competitive Edge" list → README §9 approved CE items, Phases 5–6).

### Phase 1 (desktop core + sync server)
- PySide6 desktop app instead of Tauri (Rust not installed). Tray, orb overlay, quick-input bar (Win+Alt+N),
  push-to-talk (Win+Alt+Space), kill switch (Ctrl+Alt+X / "Nova stop" / click orb).
- Wake word: Vosk small Indian-English model with a "hey nova" grammar (no custom model training needed).
- STT: faster-whisper `small` local; TTS: Edge neural voices (en-IN Neerja, hi-IN Swara, mr-IN Aarohi), SAPI fallback.
- Agents: system, files, web, media; permissions safe/ask/blocked; SQLite action log with undo.
- Supervisor restarts on crash; single instance; start with Windows.
- Sync server (FastAPI): accounts, devices, WebSocket relay with offline queue, LWW sync docs.

### Phase 2
- Provider abstraction: Claude (Anthropic SDK, manual tool loop, server web search/fetch, `fallbacks: "default"`)
  and Gemini (google-genai). Owner's key `AQ.…` is a Gemini (AI Studio) key, not Anthropic.
- Reminders/alarms/timers, memory (injected at conversation start), clipboard history (secrets never stored),
  proactive alerts (meetings, important mail, battery, morning briefing, quiet hours).
- Google agent (Gmail, Calendar+Meet, Drive, Contacts) and Microsoft agent (Outlook, Calendar+Teams, OneDrive, To Do).
- Expo phone app: sign-in, PC picker, chat, voice clips transcribed on the PC, spoken replies, Allow/Deny prompts.
- Sync server runs inside the desktop app on the LAN.

### Phase 3
- Screen Vision (`look_at_screen`), Claude computer-use toolset `computer_toolset_20260801` (one permission per task,
  corner fail-safe, batch halt, logging).
- WhatsApp via WhatsApp Desktop deep link; Telegram as the user via Telethon.
- Smart home = voice relay to Alexa/Google speaker (no public API exists).
- Meeting notes (WASAPI loopback + mic → Whisper chunks → Markdown + summary).
- MCP plug-ins (MCP SDK 2.x, Plugins tab).
- Phone link: notifications, find my phone, SMS/calls, file transfer; Kotlin Expo module `nova-phone`.

### Phase 4
- Automations (14 trigger types, Automations tab, run when Nova is idle).
- Offline mode via Ollama (`qwen2.5:3b`), automatic fallback on connection errors, "Local only" option.
- Face-to-face live interpreter (continuous listening, language pair, panel UI).
- Play Store setup: `store/` docs, two build flavors (Play build has no SMS/call permissions), generated icons.

### Fixes after the owner started using it (2026-10-09 evening)
1. **Nova crashed on launch** (6 restarts then quit): under `pythonw` there is no console; uvicorn's logging
   config crashed. Fix: `log_config=None` in `nova/sync/host.py`; `__main__.py` redirects missing stdout/stderr
   to `console.log` and logs uncaught exceptions. **Lesson: always test via `Open Nova.bat`, not only `python -m nova`.**
2. Launcher renamed `Start Nova.bat` → **`Open Nova.bat`** (cmd parsed "Start" as the `start` command).
3. **Nova didn't answer**: provider was Claude but only a Gemini key existed. Fix: auto-switch to the provider
   that has a key; speak the "need a key" message instead of failing silently.
4. **No voice**: Windows sound was muted. Unmuted; Nova now shows a notice when speaking into a muted PC.
   Nova also now speaks replies to typed commands (setting "Also speak replies to typed commands").
5. **Gemini 503 (overloaded)**: retries 2× with backoff, then fallback models
   (`gemini-flash-lite-latest`, `gemini-2.5-flash-lite`, `gemini-2.5-flash`), then a friendly "busy" message.
6. **Speed** (owner: "make it fastest"): measured `gemini-flash-latest` at 6–98 s per call vs
   `gemini-flash-lite-latest` at ~1 s with correct tool choice → switched default (settings migration v2).
   Added instant commands (`nova/core/quick.py`, no model call), TTS sentence pipelining, 0.7 s end-of-speech.
   End-to-end now: instant / 1.6 s / 2.5 s instead of ~45 s.

### Gotchas learned
- Git Bash heredocs mangle backslashes in inline Python → write patch scripts to a file instead.
- Tests that hit the instant-command path run real actions (one set the real volume) → use phrases that need the model.
- Starlette TestClient WebSockets need the sender's ack read before the receiver's message.
- PyAV is newer than faster-whisper expects → use `nova.voice.stt.decode_file`, not `faster_whisper.audio.decode_audio`.
- `requireOptionalNativeModule` keeps the phone app working in Expo Go without the Kotlin module.

---

## Session 2 — 2026-10-10

### Speech recognition: faster and more accurate (owner: "fast to answer and properly hear my words")
- Log showed Whisper unsure of the language (36–66 %, once "Dutch"), 2+ s per transcription and
  6–7 s recordings for short commands.
- Benchmarked (synthetic speech + room noise): local Whisper `small` 4.6–5.1 s and badly wrong on Hindi/Hinglish
  vs **Gemini `gemini-flash-lite-latest` audio transcription 2–4 s and correct** in English, Hindi, Marathi,
  Hinglish. (`gemini-3.5-transcribe` returned empty text.)
- New `HybridSpeechToText` in `nova/voice/stt.py`: cloud (Gemini) first, local Whisper fallback on any error;
  Whisper (~500 MB) is now loaded **only** when the fallback is needed. Setting `stt_engine` = cloud | local
  (Settings → "Speech recognition"). Prompt forces Hinglish in Roman script, never Urdu script.
- Gemini HTTP timeout must be ≥ 10 s (12 s used) — 8 s was rejected with 400.
- **Endpointing fixes** in `nova/voice/engine.py` (`_capture_utterance`, `_update_noise`):
  - Nova's own chime was being detected as speech → first 0.3 s ignored (float-sum bug: compare with epsilon).
  - Noise floor could only go down, so fans/traffic counted as speech → recordings ran to the time limit.
    Now rises slowly / falls fast and adapts in ~20 s.
  - End of speech judged relative to the speaker's own loudness; 0.3 s pre-roll keeps the first syllable.
- Tests: desktop **108 passed** (new: cloud reply parsing, hybrid fallback, endpointing with chime + fan noise).
- Code size counted: ~10,400 lines app code, ~1,240 tests, ~1,050 docs.

### Owner decisions (2026-10-11) — next build: 7 features
| Feature | Decision |
|---|---|
| Barge-in (CE-1) | Both modes, switchable; auto = any speech with headphones, "Nova" with speakers |
| Voice ID | Guest mode: unknown voices get harmless commands only |
| Daily journal (CE-10) | Track app time, window titles/documents, meetings/emails/reminders, Nova actions; evening spoken summary + on request |
| Self-learning (CE-5) | Notification with Accept/Dismiss, max 1/day, never repeat dismissed |
| Live task board (CE-2) | Floating panel beside the orb, only for multi-step requests |
| Teach by demonstration (CE-4) | Exact replay of recorded mouse/keyboard (smart AI replay later, needs Claude) |
| Web dashboard (CE-15) | PC + home Wi-Fi, Nova account login, served by the in-app sync server |

### Built (2026-10-11): the 7 features above
| Feature | Files | Notes |
|---|---|---|
| Activity tracking | `nova/core/activity.py` | foreground app + cleaned title every 5 s while not idle (>2 min = away); private windows/password managers → `[private]`; table `app_usage`, 30-day retention |
| Daily journal | `nova/agents/journal.py`, `proactive._check_journal` | tool `daily_journal(day)` collects app time, titles, meetings (Google/Outlook), Gmail counts + important, reminders, Nova actions; spoken summary at `journal_time` (21:00) once a day |
| Self-learning | `nova/core/learning.py`, `nova/ui/suggestion.py` | morning-routine detector (≥4 of last 14 weekdays, ±22 min); max 1/day (kv `last_suggestion_day`), dismissed never repeated (kv `dismissed_suggestions`), skips if already automated |
| Voice ID | `nova/voice/voiceid.py`, `nova/ui/voiceenroll.py` | sherpa-onnx + WeSpeaker ResNet34 (CAM++ rejected: scored words not voices); 4-sentence enrollment, profile DPAPI-encrypted; threshold 0.62 (owner ~0.8, others ~0.5); 0.3 s, runs parallel to STT; unclear/short → treated as owner |
| Guest mode | `assistant.py` `GUEST_TOOLS`, `GUEST_NOTE` | guests get media/volume/timer/time/web-search/smart-home only, no computer use; owner and guest never share a conversation |
| Barge-in | `engine.py` `_barge_any`, `uses_headphones` | auto = any speech with headphones (device name match), "Nova" with speakers; 3 loud blocks (0.3 s) stop TTS and start recording; noise floor not updated while Nova speaks |
| Task board | `nova/ui/taskboard.py` | `tool`/`tool_done` events → floating panel, shown only from step 2, fades 4 s after reply |
| Teach by demo | `nova/agents/demos.py` | pynput record (clicks, drags, scroll, keys) → table `demos`; stop hotkey Ctrl+Alt+R (stripped from recording); replay caps gaps at 2 s, kill switch + top-left corner abort, releases held keys; `do_taught_task` is "ask" |
| Web dashboard | `nova/sync/dashboard.py` + `dashboard.html` | mounted on the in-app sync server; only the account the PC is signed in with (409 if PC not signed in); summary, automations toggle, reminders cancel, memories forget, Ask Nova box |

- Tests: desktop **124 passed** (`tests/test_phase5.py` added). Real launch via `Open Nova.bat` clean;
  `/dashboard` serves 200.
- Gotcha: the supervisor restarted Nova while app.py and engine.py were half-patched → one-off TypeError in the log.
  Restart Nova after multi-file changes; don't trust errors timestamped before the restart.
- New deps: `pynput`, `sherpa-onnx`; model `%APPDATA%\Nova\models\wespeaker_en_voxceleb_resnet34_LM.onnx` (26 MB).

### Phone testing started (2026-10-11)
- Owner chose: Expo Go first, then real APK via EAS (owner is creating a free Expo account; needs
  `npx eas-cli login` run by the owner, then `eas build -p android --profile preview`).
- PC now on hotspot "OPPO A6s 5G" (network category Public). Firewall already allows python/pythonw/node
  inbound on Public + Private, so the phone can reach :8765 (Nova Sync) and :8081 (Metro).
- Metro started with `CI=1 npx expo start --lan` → `exp://10.166.168.193:8081`; QR saved to `Nova-phone-QR.png`
  (git-ignored). PC not yet signed in to Nova Sync at that time.

### PC shortcuts (2026-10-11)
- Created `nova/ui/nova.ico` (from store icon) and shortcuts "Nova" on the Desktop (OneDrive-redirected:
  `C:\Users\Vipul\OneDrive\Desktop`) and Start menu → `.venv\Scripts\pythonw.exe "Nova.pyw"`.
- A real installer (Nova Setup.exe for other PCs) is still not built (owner skipped it in Phase 4).

### Wake word: only "Hey Nova" (2026-10-11, owner request)
- Nova was waking on a lone "Nova" (and Vosk's small grammar mis-hears ordinary speech as "nova").
- `engine.find_wake`: needs "hey" immediately followed by the name, both conf ≥ 0.7, gap ≤ 0.8 s.
  While Nova is busy/speaking, "Nova" alone still interrupts and "Nova stop" stops her.
- Settings migration v3 drops one-word wake phrases (default `["hey nova"]`). Tests: 132 passed.

### Owner decisions: UI redesign (2026-10-11)
- Style **glassmorphism**; apply to PC window, orb + pop-ups, phone app, web dashboard.
- Extras: light/dark theme switch, home screen with quick actions, animated voice waveform, smooth animations.

### Glass UI redesign — built (2026-10-11)
- **PC** (`nova/ui/`): `theme.py` rewritten as one app-wide stylesheet with light/dark glass palettes
  (`stylesheet(mode, glass)`, setting `theme` = system|light|dark, sidebar 🌓 toggle and Settings combo);
  `glass.py` = Windows 11 acrylic (`DwmSetWindowAttribute` 38), rounded pop-ups, title-bar colour (35/36,
  needed because Windows accent-coloured title bars ignore dark mode), fade-ins; `widgets.py` = `NavTabs`
  (sidebar with QTabWidget-like API), `ChatView` (rounded fading bubbles — polish before measuring width or
  bubbles cut text), `VoiceOrb` (orb + 48-bar waveform from mic level / `tts.level`), `HomePage`
  (greeting, orb, today card with app bars, next reminder, 8 quick actions). Tab indexes shifted:
  `TAB_HOME=0`. Pop-ups now use object names (`popup`, `popupAccent`, `popupWarn`) instead of inline colours.
- **Phone** (`mobile/src/`): `theme.ts` palettes, `ui.tsx` (ThemeProvider, GlassBackground with
  `BlurTargetView`, `GlassCard` with Android `blurMethod`, `Waveform`, `FadeIn`, `Orb`); Home screen with
  greeting, quick-action glass chips, gradient bubbles, live waveform from recorder metering (dBFS → 0..1);
  settings sheet with Auto/Light/Dark + sign out; prefs gained `theme` and moved up to `App.tsx`.
  New deps: `expo-blur`, `expo-linear-gradient`. tsc + lint + expo-doctor clean; Android bundle builds.
- **Web dashboard**: glass cards (`backdrop-filter`), gradient blobs, theme toggle (localStorage),
  greeting + quick-action chips, rise/grow animations, reduced-motion respected. Bug fixed: `#login {display:grid}`
  overrode `[hidden]` → added `[hidden]{display:none!important}`.
- Previews rendered with offscreen scripts (QWidget.grab for PC pages, QWebEngineView with mocked fetch
  for the dashboard) — useful for future UI work. Tests: 132 + 6 passed.

### Phone "Hey Nova" (owner decision 2026-10-11): both
- Now: hands-free wake word **while the Nova phone app is open** (works in Expo Go).
- Later (pending): **always-on** wake word with the app closed / screen off — needs the real APK
  (on-device keyword spotting + microphone foreground service). Owner confirmed the phone mic button works.
- **Built (app-open version):**
  - PC: `split_wake()` in `nova/voice/engine.py` (tolerates "hi/ok Nova", near spellings like
    "Noah/Nava", Devanagari). Phone audio with `wake: true` → `_remote_audio` replies `wake_ignored`
    (not for Nova), `wake_heard` ("Hey Nova" alone), or transcript + result as usual.
  - Phone: `mobile/src/useHandsFree.ts` records continuously, detects speech from the meter
    (noise + 12 dB, 0.8 s end silence, 10 s max), and sends just that clip. After "Hey Nova" alone,
    Nova says "Yes?" and the next sentence (within 8 s) counts as the command.
  - Pauses while Nova speaks, while waiting for a reply, or while the mic button is used. Has a 15 s
    safety timeout if the PC never answers.
  - Switch: Settings sheet → "Hands-free". Header shows "👂 Say “Hey Nova”".
  - Fixed: "AudioRecorder has already been prepared" → `startRecording()` releases and retries.
  - Tests 140 passed; tsc + lint clean; Nova restarted via `Open Nova.bat` (single instance, sync on :8765).
  - Costs: every sentence spoken near the phone while the app is open goes to the PC → Gemini for
    transcription. Turn the switch off if that's unwanted.

### Notes for next session
- Owner hasn't seen the new UI on the phone yet (Expo Go: Metro restarted with `--clear`).
- Owner hasn't enrolled Voice ID yet (Settings → Set up my voice) — until then everyone has full access.
- Dashboard needs the PC signed in to Nova Sync (Accounts → Phone link) — not done yet.
- Voice clips now go to Google (like typed text already did); owner can switch to Local in Settings.
- Not yet confirmed by the owner with their real voice/mic — ask how recognition feels.

## Session 3 — 2026-10-11 → 2026-10-12

### Phone hands-free "Hey Nova" while the app is open — built
(details in Session 2 › Phone "Hey Nova"). Tests 140 passed at that point.

### Always-on "Hey Nova" on the phone (app closed / screen off) — owner decisions
| Question | Decision |
|---|---|
| Wake engine | sherpa-onnx keyword spotting, on-device, free |
| Sphere | **Both**: floating bubble over other apps when in use; full-screen when locked/asleep |
| Locked / screen off | Listen, wake the screen and show the sphere over the lock screen |
| After reboot | Auto-start (falls back to a "Tap to turn on Hey Nova" notification if Android refuses) |

### Always-on "Hey Nova" — built (NOT yet compiled: needs `eas build`)
- **Kotlin** (`mobile/modules/nova-phone/android/src/main/java/expo/modules/novaphone/`):
  - `NovaWakeService` — microphone foreground service, partial wake lock, 16 kHz AudioRecord,
    keeps 2 s pre-roll. On a hit: vibrate, sphere, record until 0.8 s quiet, send WAV.
    "Hey Nova" alone → speaks "Yes?" and listens 6 s. Android TTS reply. Pauses during calls and
    while the app is on screen. Notification has a "Turn off" action.
  - `WakeWord` — sherpa-onnx `KeywordSpotter` (threshold 0.2, score 1.5).
  - `PcLink` — OkHttp WebSocket per request. Sends `wake: "kws"` and `live_only: true`; handles
    transcript, confirm, result, wake_ignored and wake_heard, plus offline and errors.
  - `Sphere` + `OrbView` + `SphereActivity` — animated glowing orb with captions and Allow/Deny.
    Bubble = `TYPE_APPLICATION_OVERLAY` card. Locked or asleep → activity with
    `showWhenLocked`/`turnScreenOn`, opened directly when the overlay permission is granted,
    otherwise via a full-screen-intent notification. **Allow on the lock screen requires unlocking
    first** (`requestDismissKeyguard`).
  - `WakeSettings` — server, device and PC in SharedPreferences; **token AES-GCM encrypted with an
    Android Keystore key**.
  - `NovaBootReceiver` — BOOT_COMPLETED and MY_PACKAGE_REPLACED.
- **Bundled**: sherpa-onnx 1.13.8 `classes.jar` → `android/libs/`; `libonnxruntime.so` +
  `libsherpa-onnx-jni.so` (arm64-v8a, armeabi-v7a) → `src/main/jniLibs/` (the JNI library only needs
  onnxruntime). Model `sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01` (encoder int8,
  decoder fp32, joiner int8, 6 MB) → `src/main/assets/kws/`.
- **Build config**: `proguard-rules.pro` keeps `com.k2fsa.**` (JNI looks classes up by name).
  Manifest adds RECORD_AUDIO, FOREGROUND_SERVICE_MICROPHONE, WAKE_LOCK, BOOT, SYSTEM_ALERT_WINDOW,
  USE_FULL_SCREEN_INTENT, REQUEST_IGNORE_BATTERY_OPTIMIZATIONS. The Play flavor blocks the last two.
- **Phone app (JS)**:
  - Prefs `alwaysOn` (default on) and `alwaysOnAsked`.
  - HomeScreen configures and starts the service once the mic is allowed and a PC is picked.
  - AppState → `setAppForeground`; the in-app hands-free listener runs only while the app is active.
  - First launch walks through notifications, "display over other apps" and battery (OPPO: also Auto
    launch and Background activity).
  - Settings switch "Always listening". Sign-out calls `clearWakeLink()` (stops and forgets the token).
- **Server**:
  - A device can hold several sockets (app + background listener). The newest gets messages; when it
    closes, the previous one takes over and no false "offline" is sent.
  - `live_only` commands aren't queued.
  - New test; 7 passed.
- **PC**: `split_wake(..., max_lead=3)` for `wake == "kws"`, because the pre-roll can hold the end of
  an earlier sentence. The in-app listener stays strict. Tests 144 passed.
- **Wake-word tuning** (PC, same model, 27 Edge-TTS clips + noise):
  - `-mobile` export **crashes** with sherpa-onnx 1.13.8 (Reshape error) → use the standard export.
  - Plain "HEY NOVA" caught only 4/9 (Indian-English voices missed).
  - With 16 spelling variants (`tools/make_wake_keywords.py`): **8/9 caught, 1/18 false alarm**
    ("Hey, no way"), which the PC rejects.
- **Known limits / to verify on the real phone**:
  - Kotlin never compiled.
  - Android 14+ may refuse mic listening right after a reboot (→ tap notification).
  - Battery use not measured.
  - OEM battery killers (ColorOS).
  - The service and the app share the device id, so an app socket open in the background stops
    getting PC messages while a request runs (a few seconds).
- PC IP changed to 172.16.7.253 (new network) — the phone's saved server address may need re-entering.

<!-- New sessions: add "## Session N — YYYY-MM-DD" below with what was done, decisions, fixes and gotchas,
     and update "Current status" + "Pending / next steps" above. -->

### 2026-10-12 — first APK + Google sign-in
- EAS project `@vipulnanaware8/nova-assistant` (owner logged in). First APK build **succeeded** (Kotlin compiled first try).
  Signing SHA-1 `8F:37:18:72:5A:A3:05:FD:1F:43:E1:96:C3:A8:AD:5C:19:64:00:13`. Builds use `EAS_NO_VCS=1` + `.easignore`.
- Owner decisions: Google + email on the phone start screen, native account picker, PC too, guided Google Cloud setup.
- Built: server `/auth/google/config` + `/auth/google` (`nova_sync/google_signin.py`, links by verified email);
  PC: setting `google_signin_client_id`, `host.configure_google`, "Continue with Google" in Accounts › Phone link
  (uses the Desktop client file); phone: `@react-native-google-signin/google-signin` 16.1.5 (no config plugin, Android only),
  `src/googleSignIn.ts`, button on SetupScreen. Tests 145 + 10 passed. Second APK built: https://expo.dev/artifacts/eas/IoYe1JfdXqiyFzhfKHLJ9UOfkOT1xReBNX_lTqh5RGY.apk
- Pending owner: create Web + Android OAuth clients, paste Web client ID into Nova.
- Phone is a Samsung Galaxy A56 (SM-A566E), not OPPO. Browser install said "App not installed"; installed OK via USB adb
  (platform-tools in scratchpad). Samsung Auto Blocker must be off for USB debugging.

### 2026-10-12 — Phone becomes a standalone assistant (owner: "separate app like ChatGPT/Gemini, not a phone link")
- Owner decisions: Gemini direct from the phone; abilities = chat/voice + phone actions + Google (Gmail/Calendar)
  + camera; PC link = optional extra (Settings › "Control my PC"); sign-in = Continue with Google (or no account).
- Native (Kotlin, `modules/nova-phone`): `Gemini.kt` (REST, model fallbacks, transcribe, web_search grounding),
  `PhoneTools.kt` (22 tools: call/SMS/WhatsApp/contacts, alarm/timer/reminder, open app, torch, volume, maps,
  YouTube, website, battery, remember/forget, Gmail search/read/send, Calendar list/add; risky ones confirm),
  `NovaBrain.kt` (tool loop, history, memory, `WakePhrase`, `AppBridge` events, `VoiceUi` = in-app events or sphere),
  `NovaWakeService` now: wake word OR app mic button → record → Gemini transcribe (+ "Hey Nova" check) → brain → TTS.
  `PcLink.kt` deleted. Gemini key AES-GCM via Android Keystore. Google tokens via `GoogleAuthUtil` (play-services-auth).
- JS: `App.tsx` → Welcome (Google / no account) → Gemini key → `Assistant.tsx` (chat, mic, camera/gallery, quick
  actions, settings). PC screens only via Settings; their always-on/hands-free code removed.
- Earlier today: mic handover bug fixed (native lifecycle `OnActivityEnters*`), verified listening via adb logcat.

### 2026-10-12 — Phase 5/6 finished (owner: "do both phases")
- Owner choices: routing = auto + cost cap; personality = persona + voice + name; family = voice-recognised
  profiles (kids mode); marketplace/API = local .nova files + local REST API + Python SDK (no public servers).
- **Smart routing & cost** (`nova/core/usage.py`): `pick_model` per new conversation (Gemini lite ↔ 2.5-flash,
  Claude haiku ↔ opus), `HARD_HINTS`/length heuristic; token usage recorded from both providers into table
  `usage`; ₹ estimate (Gemini free tier = ₹0, `usd_to_inr` 84); `monthly_budget_inr` cap forces the cheap model.
  Settings shows month cost; dashboard card; `usage_report` tool; tests patch routing off by default
  (`conftest.no_smart_routing`, marker `routing`).
- **Knowledge graph** (`nova/agents/knowledge.py`): tables `kg_entities`/`kg_facts`; tools kg_add/kg_query/kg_forget;
  names mentioned in a message inject "Known connections"; dashboard card.
- **Personality** : `persona` (friendly/formal/funny/crisp) in the system prompt; assistant name → wake phrase
  "hey <name>" (Vosk vocabulary may not know unusual names); voice pickers (Edge voices) with ▶ Preview, applied live.
  Phone: persona + name (wake word on the phone stays "Hey Nova").
- **Family profiles**: `VoiceID.enroll_member/identify/remove_member` (secure_store "voice_members"); engine now
  passes the speaker dict; Assistant `speaker` kinds owner/adult/kid/guest — kids get `KID_TOOLS` + kid-safe note,
  adults lose `OWNER_ONLY_AGENTS` (mail, files, phone, messaging…), computer use owner-only; memories per profile
  (`memories.profile` column via storage `MIGRATIONS`). Settings › Family: Add / Remove.
- **Skills marketplace** (`nova/agents/skills.py`): 6 starter skills, export/import `.nova` (automations + taught
  tasks), imports arrive switched off after a confirm dialog listing everything. Plug-ins tab › Skills.
- **Developer API** (`nova/sync/devapi.py`, `/api/v1`, header X-Nova-Key, key in Credential Manager, off by default)
  + `sdk/nova_sdk.py` + `docs/DEVELOPER_API.md`.
- **Device handoff**: dashboard "Continue the conversation" shows the PC chat; asking there continues it.
- Verified: 154 desktop tests, off-screen UI build, Nova restarted (supervisor respawned child with new code),
  `/api/v1/status` → 403 while off, `/dashboard` 200. Phone APK with personality building.
- Pending (owner): plug in the phone so `scratchpad/setup_phone.sh` installs + grants + enters the key; Google Cloud
  setup; link PC accounts; Voice ID + family enrolment. `ollama pull qwen2.5:3b` running in background.


### 2026-10-12 — Login first, then the app (owner: Google login on desktop, web page and phone)
- Owner choices: desktop login once then remembered; **Google only** (no email fallback); web page = Google on the
  PC's own browser (Google only allows localhost/https), other devices use a one-time code / QR from the desktop app.
- Desktop: `nova/ui/login.py` LoginDialog shown by `app.run()` before the Controller when `settings.login_email`
  is empty; `google_account.sign_in_identity()` (Desktop OAuth client, openid/email/profile). First account becomes
  `owner_email`; other accounts are refused. The login's ID token also signs the PC in to Nova Sync
  (`Controller.finish_google_login`, retries while the in-app server starts). Tray › Sign out clears the login and
  exits with code 3 → supervisor restarts at the login screen (`RESTART_CODE`).
- **Needs the Desktop OAuth client JSON imported** (login screen has an Import button) — until then the PC is
  locked at the login screen. Nova was NOT restarted after this change for that reason (owner hasn't done Google
  Cloud setup yet).
- Web page: Google button (GIS) when opened on localhost and a Web client ID is set; elsewhere a 6-digit code
  (`/api/dash/code`, 5 min, single use, 5 tries) from Accounts › Phone link › "Web sign-in code" (QR with #code=).
  Email/password form removed.
- Phone: "Continue without an account" removed; old guest profiles go back to the Google screen.
- Tests: desktop 155, server 10; login dialog renders off-screen. Phone APK building.
- 2026-10-13: Phone Google sign-in keeps failing with DEVELOPER_ERROR (code 10) although the APK SHA-1 is
  verified correct → the Android OAuth client in the owner's Google Cloud is missing/wrong (couldn't be checked:
  no access to the owner's console, and Google has no API to create OAuth clients). Owner chose **"Skip Google for
  now"**: phone "Continue without an account" restored; PC login screen got "Continue without Google"
  (`login_email = "local"`, tray › Sign out shows the login again). This PC set to "local" and restarted (sync on
  10.166.168.193:8765). Offline model qwen2.5:3b downloaded.

### 2026-10-13 — Soft iOS-style redesign (owner choice) + quiet phone notification
- Owner chose: iOS-style soft look; animations = voice-reactive orb, typing effect, smooth transitions, animated
  background; hide Nova's icon from the phone status bar.
- Phone: `theme.ts` iOS palettes (#f2f2f7 / black, indigo #5e5ce6, cyan #64d2ff); `ui.tsx` rewritten — drifting
  pastel blobs, soft cards with shadow (no blur), `Orb` modes idle/listening/thinking/speaking + live `level`,
  `TypingText`, `ThinkingDots`, `PressScale` (spring + expo-haptics), springy `FadeIn`. Assistant uses them;
  native service emits `level` events while listening in-app. Foreground notification moved to new channel
  `nova_listening_quiet` (IMPORTANCE_MIN → no status-bar icon); tap-to-start prompt on `nova_wake`.
- PC: `theme.py` iOS palettes + solid accent buttons, 20-22 px radii, `accent_soft` fills; ChatView types Nova's
  replies word by word; orb colours updated. Off-screen render checked (light + dark).
- Web: iOS palette, three drifting blurred blobs, springy cards, pill buttons, typing reply + bouncing dots.
- Tests 155 passed; Nova restarted (dashboard 200). Phone APK building; installs via setup_phone.sh when connected.
- 2026-10-13: Phone set up via adb (Continue without an account + Gemini key typed from Credential Manager);
  standalone brain verified answering in-app; false wake "Hey, no, bro…" correctly rejected by WakePhrase.
  Bug fixed: input bar under Android's navigation buttons → `react-native-safe-area-context` (SafeAreaProvider,
  insets on header/input bar). Gotcha: the animated background keeps the UI "never idle", so `uiautomator dump`
  fails — use `adb exec-out screencap` + coordinates instead.

### 2026-10-13 — Plug-in catalog (owner: "add all plugins that Claude has")
- Owner choice: one-click catalog + no-login plug-ins switched on.
- `nova/core/plugin_catalog.py`: 16 MCP servers. ON by default (no account): files (Documents/Desktop/Downloads/
  Pictures, OneDrive-aware), web-fetch, time, browser (Playwright on Edge), sqlite (Documents\nova.sqlite),
  sequential thinking, memory graph. In the catalog: Context7 docs, git, GitHub, Notion, Slack, Brave search,
  Google Maps, PostgreSQL. Keys asked once and kept in Credential Manager (`secret_env`, never settings.json);
  `mcp_host` injects them or reports "needs key: …". Python servers run from a separate venv
  `%APPDATA%\Nova\plugins-venv` (fetch, time, sqlite, git) so they can't clash with Nova's MCP SDK 2.x
  (they pin mcp 1.x). Gotcha: `mcp_server_sqlite` has no `__main__` → use its `mcp-server-sqlite.exe`.
- Plug-ins tab: "Plug-in catalog" combo + Add (key prompt); first start adds the default ones once
  (`plugin_catalog_added`). Table save keeps catalog-only fields.
- Verified: all 7 default plug-ins connect in the real app (58 tools); a real Gemini request used the time
  plug-in; with all plug-ins loaded the model sees 121 tools and answers in ~2 s. Tests 157 passed.

## Session 4 — 2026-10-14

### ChatGPT-style login with Firebase (owner: "make login platform like ChatGPT, auth from Google")
- Owner choices: buttons **Google + Microsoft + email/password + phone OTP**; make Google work via **Firebase wizard**
  (Firebase creates the OAuth clients itself — the earlier hand-made Google Cloud Android client never worked).
- Server: `nova_sync/firebase_auth.py` (`verify_firebase_token`, audience = project id, issuer check; phone-only
  users → `<digits>@phone.nova`), endpoints `/auth/firebase/config`, `/auth/firebase` (same email = same account).
- PC: `nova/sync/login.html` + `login_page.py` at **/login** — ChatGPT layout (orb, "Welcome to Nova", Continue with
  Google / Microsoft / phone, OR, email → password step that turns into sign-up, forgot password, OTP step) using the
  Firebase JS SDK 10.12.2 from gstatic; config injected as `window.NOVA_FIREBASE` from `settings.firebase_config`
  (public web config). Desktop `LoginDialog` rewritten: **Log in / Sign up for free** open the page in the browser
  with a one-time nonce; `/api/login/desktop` (localhost only) hands the Nova token back; the dialog polls, saves
  `login_email`, stores the Sync token and registers the PC. "Set up login (paste Firebase config)…" parses the
  `firebaseConfig` snippet. `host.start()` made idempotent (login screen starts the server early).
  Web dashboard: "Log in" → `/login?next=/dashboard` when Firebase is set up; 6-digit code stays for other devices.
- Phone: `@react-native-firebase/app`+`auth` 26.4.0; `src/firebaseAuth.ts` (Google via GoogleSignin webClientId →
  `GoogleAuthProvider.credential`, Microsoft via `signInWithPopup(OAuthProvider)`, `signInWithPhoneNumber`, email
  sign-in/sign-up/reset); `Welcome.tsx` rewritten in the same ChatGPT layout. Only active when
  `mobile/google-services.json` exists: `app.config.js` adds the plugins + `googleServicesFile` + web client id,
  `react-native.config.js` excludes RNFirebase from autolinking otherwise (verified both ways).
- Tests: desktop 158, server 12; tsc + lint clean; `/login` serves 200 after restart (first start is slow ~40 s).
- Setup steps for the owner: docs/SETUP.md › "Login like ChatGPT (Firebase)". Phone build waits for google-services.json.

### 2026-10-14 — Firebase project set up (done by Claude via firebase-tools; owner did the browser login + 1 click)
- `npm i -g firebase-tools@14`; owner ran `firebase login` in a window. Created project **nova-assistant-1014430**
  ("Nova"), web app `1:501529316497:web:00bc012fd3834dcad14330` (config saved to `settings.firebase_config`),
  Android app `1:501529316497:android:00b229a7e57cc023d14330` (com.nova.assistant).
- Owner clicked Authentication → Get started → Google → Enable. Firebase then refused the Android OAuth client:
  **"An identical OAuth client already exists"** — the old hand-made Android client (same package + SHA-1) lives
  in another of the owner's Google Cloud projects (that's also why phone Google sign-in always gave DEVELOPER_ERROR).
  There is no API to delete OAuth clients, so instead: **new Android signing key** `mobile/credentials/nova-release.jks`
  (password in Credential Manager `Nova/android_keystore_password` + `mobile/credentials.json`, both git/eas-ignored),
  `eas.json` preview `credentialsSource: "local"`. New SHA-1 `90:78:D9:85:2D:BF:5B:A7:57:E1:DE:56:B2:F1:08:36:20:86:1A:33`,
  SHA-256 `55:BE:F5:…:2C:2A`; old SHAs removed from Firebase, new ones added → Firebase auto-created the Android
  client; `mobile/google-services.json` downloaded. **Installing this build needs an uninstall** (signature changed).
- Email/Password + Phone enabled via Identity Toolkit admin API (`config` PATCH) using the CLI's token
  (`scratchpad/fb_auth_setup.py`; initializeAuth needs billing, but once Google was enabled in the console the
  config existed). Microsoft not enabled (needs an Azure app).
- Verified end to end: REST sign-up → `/auth/firebase` on the running Nova → 200; test user deleted.

### 2026-10-14 — No Gemini key on the phone (owner chose Firebase AI Logic) + "fix all future bugs"
- Owner asked why the phone always asks for a Gemini key (it was wiped by the reinstall). Chose **Firebase AI Logic**:
  enabled firebasevertexai / generativelanguage / firebaseappcheck / apikeys APIs, created a Gemini key restricted to
  generativelanguage (server-side only), stored it in the AI Logic config (`PATCH firebasevertexai v1beta
  projects/{p}/locations/global/config {generativeLanguageConfig.apiKey}` — `scratchpad/fb_ai_config.py`).
  Endpoint: `https://firebasevertexai.googleapis.com/v1beta/projects/nova-assistant-1014430/models/{model}:generateContent`
  with the app's public Firebase key. `gemini-2.5-flash-lite` is "not available to new users" → models now
  flash-lite-latest, 3.5-flash-lite, 2.5-flash-lite, flash-latest (404 → next model). Tool calling verified.
- Kotlin: `Gemini.Access` (Firebase project id + `google_api_key` resource, `X-Android-Package`/`X-Android-Cert`
  headers; personal key only as fallback); `hasGeminiKey` true with Firebase → the key screen is skipped.
  App Check NOT enforced yet (later: Play Integrity) — anyone with the APK could use the quota.
- Phone login bug: Firebase options were hidden because `NativeModules.RNFBAppModule` is null on the new
  architecture → `firebaseReady` now calls `getApp()` (verified the APK contains config + RNFirebase classes).
- **tools/check_all.py** (new CLAUDE.md rule 6): tests, phone tsc/lint, live Nova smoke test, Firebase AI call,
  new ERRORs in nova.log, phone crash buffer. Its first run found a real bug: **httpx.ReadError (Wi-Fi drop
  mid-reply) wasn't caught → worker thread died, no reply** → gemini.py catches `httpx.TransportError` as a
  connection error (offline fallback); Assistant.handle has a catch-all that answers instead of going silent.
  Regression test added (159 passed). Phone: `ErrorBoundary` ("Something went wrong / Try again").

### 2026-10-15 — API errors fixed (owner: "resolve API error")
- **Gemini 404**: Google retired `gemini-2.5-flash` / `-flash-lite` ("no longer available"); smart routing sent hard
  questions to `gemini-2.5-flash`. Now strong model = `gemini-flash-latest`, fallbacks = flash-lite-latest,
  3.5-flash-lite, flash-latest; any 404 marks the model dead and moves on (no retry waits). Settings migration v4
  rewrites retired model names. Retry waits cut (main model 0 s + 1 s, then backups): hard question 18 s → 8 s.
- **Edge TTS 403** (Microsoft changed its token): edge-tts 7.2.8 → 7.3.1 (requirements pinned `>=7.3.1`);
  neural voice verified again (was falling back to the robotic offline voice).
- Model availability on the owner's key today: flash-lite-latest OK 1.2 s, 3.5-flash-lite OK 1.2 s,
  flash-latest / 3.5-flash 503 (high demand), 2.5-* 404.
- Regression tests for 404 fall-through and the migration; 161 passed; check_all passes.

### 2026-10-15 — Nova website (owner: "NOVA WEBSITE")
- Owner choices: web app like chatgpt.com, on the free Firebase address → **https://nova-assistant-1014430.web.app**.
- `web/public/index.html` (single file, no build): Firebase JS SDK 10.12.2 login (Google popup, phone OTP, email/password
  + sign-up + forgot password), sidebar with chats saved per user in localStorage, new/delete chat, speak replies,
  Gemini via Firebase AI Logic REST (same no-key setup as the phone), photo attach, mic (webkitSpeechRecognition),
  typing effect, iOS soft theme light/dark, mobile drawer. `web/firebase.json` + `.firebaserc`.
- `tools/deploy_web.py`: Firebase Hosting REST deploy (`firebase deploy` crashes on low RAM). Uses the CLI's saved login.
- Bugs found while testing: nested `<button>` in the chat list (→ div); **Google Search grounding returns 429 (0 free
  quota)** → web retries without search (remembered per page load), 500/503 jumps to the next model; phone
  `Gemini.webSearch` falls back to a plain answer with a "may be out of date" note (not yet in an APK).
- Verified with Playwright (Edge, headless) using a temporary email user (deleted after): login → chat → "12 times 7 is 84."
  Gotcha: `msedge --headless --dump-dom --virtual-time-budget` shows the page blank (Firebase never resolves under
  virtual time) — use Playwright (`npx playwright` cache) instead.
- `check_all.py` gained "Nova website online" + "up to date" (byte compare; text compare broke on CRLF). All checks pass.


### 2026-10-15 — NVIDIA API as an AI provider (owner: "change API key which is more efficient" → chose NVIDIA, PC only)
- New `nova/core/providers/nvidia.py`: OpenAI-compatible `https://integrate.api.nvidia.com/v1/chat/completions`
  via `requests` (no new dependency), tool calling, default model `meta/llama-3.3-70b-instruct`
  (setting `nvidia_model`), fallbacks llama-3.1-70b / 3.1-8b; 404/410 → next model, 5xx/timeout → retry,
  401/403 auth, 429 rate_limit, network → connection (offline fallback). Screenshots aren't sent (text-only model).
- Key `nvidia_api_key` in Credential Manager (or env `NVIDIA_API_KEY`); Settings has "NVIDIA (build.nvidia.com)"
  in the model list + an "NVIDIA API key" row (must start `nvapi-`). Translation (interpreter) uses it too;
  usage cost counted as ₹0 (`nvidia_free_tier`). Speech recognition still uses the Gemini key. Phone/web unchanged.
- check_all found `asyncio: Unclosed client session / Task was destroyed` in nova.log: stopping speech mid-sentence
  broke out of edge-tts's async stream without closing it → `tts._edge_synthesize` now uses `contextlib.aclosing`.
- Regression tests `tests/test_nvidia.py` (provider round trip, fallbacks, error kinds, TTS stream close). 169 passed;
  Nova restarted via `Open Nova.bat`; check_all all pass.

### 2026-10-15 — Paste any AI key (owner: "any API key pasted should run like all available API keys in market")
- Owner choices: key step right after sign-in **and** one universal box in Settings; keep all keys and **auto-switch**;
  recognise **all major providers**.
- `nova/core/aikeys.py`: `SPECS` for Claude, Gemini, OpenAI, OpenRouter, NVIDIA, Groq, xAI, Perplexity, Cerebras,
  Hugging Face, Fireworks, Together, DeepSeek, Mistral. `candidates()` by prefix (sk-ant-, AIza/AQ., sk-proj-, sk-or-,
  nvapi-, gsk_, xai-, pplx-, csk-, hf_, fw_, tgp_v1_); ambiguous `sk-…` (OpenAI/DeepSeek) and prefix-less keys
  (Mistral/Together) are tried online via GET /models (OpenRouter via /key, since its /models is public).
  `choose_model()` = first preferred model the key has (exact or dated id). `settings.ai_keys` = priority list
  [{provider, model}]; keys in Credential Manager (`<id>_api_key`; old anthropic/gemini/nvidia names kept).
- `providers/openai_compat.py` (replaces nvidia.py): one provider for every OpenAI-style API; 404 → next preferred
  model, 402/429 → rate_limit, Perplexity gets no tools (no function calling).
- `Assistant(..., chain=entries)`: on auth / rate_limit / overloaded / other errors it moves to the next saved key
  (`_run_with_failover`, event `provider_switch` → status line). Connection errors don't burn through keys
  (offline fallback as before). Interpreter translation works with any provider.
- UI: `nova/ui/keydialog.py` "Connect your AI" after sign-in (only when no key is saved; Skip remembered via
  `ai_key_prompt_done`). Settings: "AI model" = Online (my AI keys) / Local only; "AI keys" list (in-use first,
  Use first / Remove) + paste box with Connect (checked in a worker thread).
- Live: owner's Gemini key detected + answered via the chain (2.7 s); fake Groq key rejected by Groq → switched to Gemini.
- check_all found an MCP `memory_graph` start failure (transient npx hiccup; server fine when run by hand) → plug-ins
  now retry start up to 3× (3 s apart), ERROR only if all fail. Regression tests: `tests/test_aikeys.py`,
  `test_mcp_plugin_retries_failed_start`. 196 passed; Nova restarted via `Open Nova.bat`; check_all all pass.
- Gotcha: offscreen Qt renders garbage glyphs even with QT_QPA_FONTDIR — layout checks only. Test scripts that import
  numpy may die with "OpenBLAS memory allocation failed" on this low-RAM PC → set OPENBLAS_NUM_THREADS=1.

### 2026-10-15 — Website answered with pictures (owner: "giving answers in photo, I don't want that")
- The website sent the `generate_image` tool with every message, and the lite model replied with pictures to normal
  questions. Now `wantsImage(text)` (make/draw/create/bana… + image/photo/logo… words, or a message starting with
  "draw/paint/sketch") decides whether the tool is offered at all, and the system prompt says "always answer in text".
- Gotcha: patching JS regexes through a Python heredoc turned `\b` into a backspace char → patch via a script file.
- Regression test `tests/test_website.py` (runs the detector with node). Deployed.

## Session 5 — 2026-10-16

### Hermes Agent features (owner: "from this hermes-agent which feature can we add" → chose all 4)
- Compared with NousResearch/hermes-agent; Nova already had memory, MCP, automations, any-provider keys.
  Owner picked: Telegram bot, self-made skills, remembers past chats, scheduled AI jobs.
- **Past chats** (`nova/core/history.py`): table `chat_log` + FTS5 `chat_fts` (LIKE fallback), every request/reply
  per Voice ID profile (guests not kept), 365 days; tools `search_past_chats(query, day, last_days)`,
  `clear_chat_history` (ask). **Auto memory**: prompt says save lasting facts without "remember"; every 6th turn
  a hidden "[memory check]" nudge. Settings `chat_history`, `auto_memory`.
- **Self-made skills** (`nova/core/learned.py`): `Assistant._trace` records tool calls; after a request with ≥2
  successful task tools (bookkeeping tools ignored, last step must succeed) `learned.learn` saves/refines a skill
  (keyword Jaccard ≥ 0.5 or same tool sequence → update steps, uses+1). Similar later requests get a
  "[learned skill …] steps that worked" block. No extra model calls. Tools list_learned_skills / forget_learned_skill.
- **Scheduled jobs**: trigger `once` (date + time, fires up to a day late if Nova was off, then disables itself);
  `automations.deliver` column (pc | telegram) via storage MIGRATIONS; `create_automation(deliver=…)`; skills
  export/import keep it; `_run_automation` sends to Telegram (falls back to a PC alert with a hint).
- **Telegram bot** (`nova/core/telegram_bot.py`): Bot API long polling with `requests` (no new dependency, no open
  port); token in Credential Manager `telegram_bot_token`; pairing = send the 6-digit code shown in Accounts ›
  Telegram bot → `telegram_bot_chat_id`; other chats → "This Nova is private"; private chats only. Voice notes →
  STT on the PC; photos/files → attachments; `/stop`; confirmations = inline Allow/Deny (120 s, wrong chat ignored);
  generated files sent back; replies split at 4000 chars. Controller: `submit(..., telegram=chat)`, `_tg` drives
  confirm + reply routing; source tag `[telegram]` in the prompt.
- Bug found by the new tests: a guest request left the memory profile contextvar at "guest", so a later
  `remember` in the same thread saved under the guest → conftest resets the profile after each test.
- `check_all.py` now sets OPENBLAS_NUM_THREADS=1 (random OpenBLAS crash at 1 GB free RAM); phone lint/tsc can crash
  Node for the same reason → rerun alone.
- Tests: `tests/test_hermes.py` (12) → 227 passed; window builds off-screen; Nova restarted via `Open Nova.bat`
  (new tables present in the real nova.db); check_all all pass (phone lint after a retry).
- Not yet tried live: a real Telegram bot (needs the owner's BotFather token).


### 2026-10-16 — Website: "Top news in India today" → "Sorry, I didn't get an answer"
- Cause: Google Search grounding has 0 free quota (429) and without it Gemini has no live news. Owner chose the
  **free news feed** (not billing): news questions (`wantsNews`: news/headlines/khabar/samachar/खबर/बातम्या…) fetch
  Google News India RSS (top stories, or a search feed for the topic words; Hindi feed for Devanagari) through
  **api.rss2json.com** (free, CORS `*`; allorigins was down, corsproxy needs a key, GDELT rate-limits) and pass the
  headlines (last 2 days) to the model; source chips link the articles. Weather/prices still have no live data.
- Empty model answers now retry once without tools and say "couldn't get an answer (reason)" instead of the bare message.
- Verified in Edge via Playwright with a temporary user (deleted): "Top news in India today" and "cricket news" →
  real summaries with sources. Regression test `test_news_questions_get_live_headlines`; 228 passed; check_all all pass.

### 2026-10-16 — "Not working like Hermes" → real agent on the PC (owner chose: PC agent + website + phone + Telegram)
- Found: no chats/skills recorded on the PC since the restart (owner was testing the website/phone, which don't have the
  Hermes features yet); Telegram bot never connected (needs the owner's BotFather token); Nova had no terminal/code tools.
- **PC agent** (`nova/agents/terminal.py`): `run_command` (PowerShell/cmd) and `run_python` (script saved in
  `%APPDATA%\Nova\scripts`, run with the venv python.exe), both **ask** with the exact command/script, output captured
  (6000 chars, middle cut), timeout 5-600 s, owner-only (`OWNER_ONLY_AGENTS` + "terminal"). **Sub-agents**:
  `delegate_tasks(tasks)` → up to 4 helpers in parallel threads, each a fresh provider conversation
  (`_spawn_provider`), SAFE-level tools only, 10 steps, results combined. Prompt: "you are an agent… fix your own errors".
  Task-board labels added. Agent words (install, terminal, python, organize, all files…) route to the strong model.
- **Live finding**: the lite model invented "173 GB free" (C: really has **0.2 GB free of 300 GB** — explains the random
  test/Node crashes); the strong model was right but `gemini-flash-latest` is overloaded (503, 16-45 s).
  → `gemini_strong_model` = **gemini-3.5-flash** (~2 s; settings migration v5) and strong requests fall back to other
  strong models (`STRONG_MODELS`) before the lite ones. Same request: 45 s wrong-prone → 6.8 s correct.
- Owner asked "Gemini not responding, change API key?" → key is fine (no auth errors); the free models are overloaded /
  some features have 0 free quota. Suggested adding a free second key (e.g. Groq) — Nova auto-switches.
- Tests: `tests/test_agent.py` (6) + strong-fallback regression → 235 passed; Nova restarted via `Open Nova.bat`
  (settings v5 applied); check_all all pass.
- **Still to do from the owner's choice:** Hermes features on the website (memory/past chats/skills via Firestore) and
  on the phone (new APK); Telegram walkthrough with the owner.

### 2026-10-16 — Freed C: drive (0.2 GB → 37.6 GB free of 300 GB), owner request
- Cleared caches: npm 5.8 GB, Gradle caches/wrapper 2.5 GB, pip 1.4 GB, temp files older than 1 day (9.7 GB total).
- Owner chose: both Kali .7z archives (extracted VM kept), downloaded films in Downloads (personal IMG_*.MOV, screen
  recordings, SIH videos, aarti video kept), installers (OllamaSetup, mongodb .msi, 2× postgresql .exe, postgres +
  Proteus .zip; their extracted folders kept) → Recycle Bin, then emptied with the owner's OK.
- Left for the owner to decide: Docker WSL disk 12.2 GB, Clipchamp cache 13.9 GB, extracted Kali VM 14.8 GB, OneDrive 16 GB.
- Owner then asked: deleted both Kali VirtualBox VMs ('kali', 'kalinew' via VBoxManage unregistervm --delete; VM 'vipul' kept) + the Kali folder, and reset Clipchamp (Reset-AppxPackage). C: free: 66 GB.

### 2026-10-16 — "Nova not responding / should do everything, on web, app and desktop"
- Live test with the owner's key: weather/news/IPL questions only **opened a browser search** (Gemini has no web
  search tool; Google Search grounding = 429 on the owner's key too), and "15% of 2400" asked to run a Python script.
  Log also showed a DNS outage at 09:16 (Wi-Fi), now fine.
- **PC** `nova/agents/live.py`: `get_weather` (Open-Meteo geocoding + forecast, prefers Indian places, IP city default),
  `get_news` (Google News RSS), `search_web` (Bing results page with real URLs decoded from `u=a1<base64>` + top-3
  pages read in parallel → best-matching sentences + Wikipedia summary). Prompt: answer with facts, never just open a
  browser search; do arithmetic yourself. **Hard cap 3 search_web calls per question** (lite model did 7-11, 65 s).
  Results: weather 6 s, news 6 s, IPL 11 s (1 search), all correct. Guests may use the three live tools.
- **Website**: real tool loop (≤5 rounds, functionResponse, model turn kept for thought signatures) with get_weather
  (Open-Meteo, CORS ok), get_news (rss2json), search_wikipedia (origin=*), remember/forget_memory (localStorage per
  account, injected into the prompt), search_past_chats (all saved chats). Google Search grounding no longer tried
  (searchOff=true). Verified in Edge: weather, "2026 IPL final" (RCB beat GT), memory recalled in a new chat.
- **Phone** (`LiveTools.kt`): same weather/news/Bing+Wikipedia search, `ChatLog` (last 400 exchanges, SharedPreferences)
  + `search_past_chats`, auto-remember prompt, pictures only when asked, search cap 3. EAS build
  6f85e781 started (phone not connected; install from the link). Kotlin not compiled locally.
- Tests: `tests/test_live.py` (5) + website tool test → 241 passed; Nova restarted; check_all all pass.
- Gotcha: the temp cleanup emptied `scratchpad/pt/platform-tools` (adb) → re-extracted from `pt.zip`.
- EAS build 6f85e781 **finished** (Kotlin compiled): https://expo.dev/artifacts/eas/7j7dD0ksFgyoAyJMfp1KG2fEdcZRZanzEJSzT7qcpIo.apk — not yet installed (phone not connected).
- Website **full web search** (owner: "all websearch can it do"): `search_web` = DuckDuckGo HTML results read through
  **r.jina.ai** (free, CORS allowed; Bing via jina is blocked for abuse, rss2json can't read Bing) → titles, snippets,
  real URLs (uddg=), source chips; cap 3 per question. Verified in Edge: petrol price Pune ₹111.90, IPL 2026 final,
  Phoenix Mall Sunday timings. Now web search works on PC, phone (new APK) and website.

### 2026-10-16 — WhatsApp: chat with Nova like a contact (owner chose the official Meta Cloud API)
- `nova/core/whatsapp_bot.py`: separate webhook-only FastAPI server on **127.0.0.1:8766** (only `/whatsapp/webhook`;
  the sync server/dashboard are NOT exposed) + **Cloudflare quick tunnel** (`cloudflared`, auto-downloaded to
  `%APPDATA%\Nova\bin`, no account). The trycloudflare URL changes each start → Nova re-registers the webhook itself
  (`POST /{app-id}/subscriptions` with app-id|app-secret, fields=messages, random `whatsapp_verify_token`).
  POSTs need a valid `X-Hub-Signature-256` (app secret); only `whatsapp_owner` is answered; duplicate deliveries
  ignored. Text, voice notes (STT on the PC), photos/files; Allow/Deny = interactive reply buttons; generated files
  uploaded back; replies split at 4000. Token + app secret in Credential Manager (`whatsapp_token`,
  `whatsapp_app_secret`). Accounts tab: Phone number ID, App ID, your number, token, app secret → Connect.
- Automations `deliver` gained "whatsapp" (works only within 24 h of the owner's last WhatsApp message — Meta needs
  approved templates otherwise; Nova falls back to a PC alert explaining that).
- Bug found by the tests: with `from __future__ import annotations`, a locally imported `fastapi.Request` made
  FastAPI treat `request` as a required query param (422) → module-level import.
- Verified: tunnel from the internet → verify challenge 200, `/dashboard` through the tunnel 404.
  Tests `tests/test_whatsapp.py` (6) → 247 passed; Nova restarted; check_all all pass.
- **Owner to do:** Meta developer app + test number setup (steps in the chat / SETUP.md), then paste the 5 values.
- **Live 2026-10-16 (done in the owner's Chrome via Claude in Chrome):** owner registered as Meta developer + created
  business portfolio "VIPUL" (accounts/terms done by the owner or with explicit yes); app **Nova Assistant**
  (App ID 1820672075613748), WhatsApp test number **+1 555 204 3254** (Phone number ID 1360060697191660, WABA
  1128999946304196), recipient +91 99706 59793 verified. Owner pasted the token + app secret into Nova himself
  (Claude must not enter tokens/secrets). **First WhatsApp chat worked**: "Hi" → reply; "Give me pune news" → real
  headlines. Webhook re-registers after restarts (verified). Added webhook logging (delivery received / bad signature).
- Pending: the token is the 24-hour temporary one → set up a permanent System-user token. Noticed: the 09:18 morning
  briefing printed placeholders ("[events]", "[unread_emails]") because Google isn't linked → fix the briefing prompt.

## Session 6 — 2026-10-17

### Play Store readiness (owner: "is it ready, upload app on Play Store" → chose "fix all code blockers", drop Gmail)
- Audit: missing AI-answer reporting, in-app + web account deletion, App Check, Gmail restricted scope (CASA review),
  privacy policy outdated/offline, no Play build yet. Owner-only: Play developer account ($25 + ID), 12 testers × 14
  days closed test, foreground-service video.
- **Phone**: `src/support.ts` (support email, privacy/delete URLs, `isPlayBuild`, `reportUrl`); ⚑ Report under every
  Nova answer (mailto with the answer quoted); Settings › Privacy policy + **Delete my account and data**
  (`deleteFirebaseAccount` → `NovaPhone.wipeData()` = memories, chat log, personal key, Google account; handles
  requires-recent-login); quick action "emails" → "news" in Play build; Google scopes = Calendar only in Play build.
- **Kotlin**: `AppCheck.kt` (Play Integrity in Play builds, debug provider otherwise; `X-Firebase-AppCheck` header on
  Firebase AI Logic calls; firebase-bom 34.18.0 = RNFirebase 26.4.0's); `isPlayBuild` = SEND_SMS not in the manifest
  (removed by blockedPermissions) → PhoneTools hides call/send_sms/gmail_* and asks Calendar-only scope.
  Not enforced yet: needs the Play App Signing SHA-256 registered (steps in store/play-console.md).
- **Website**: `privacy.html` (rewritten for the standalone app: Firebase Auth, AI Logic, wake word on device, live-info
  services, Play Integrity), `delete-account.html` (steps + email/password delete form), menu Privacy · Delete account
  (deleteUser + local chats/memories wiped), ⚑ Report on answers. Verified in Edge with a temp user: delete → account gone.
- `store/play-console.md` rewritten (data safety table, URLs, AI content, microphone FGS text + video script, App Check
  enforcement steps); release checklist updated. eas.json production uses the local upload key.
- Tests: website/phone policy tests → `tests/test_website.py` 5 passed. Play build (.aab) f82f2886 started.
- Play build f82f2886 **finished** (Kotlin + App Check compiled): https://expo.dev/artifacts/eas/uSF3WkkzlOQiwM9PiyJ9tnEBSESMbT5tay9tteX6FFs.aab — owner uploads it to Play Console › Internal testing.

### 2026-10-17 — "All features everywhere" → one brain on the PC (owner chose "PC is the brain")
- Firebase **Realtime Database** created (asia-southeast1, `nova-assistant-1014430-default-rtdb`, free tier) via the
  CLI token; rules: everything denied except `nova/<uid>` for that signed-in user (anonymous read → 401).
- `nova/core/relay.py`: PC signs in as the owner with a Firebase **refresh token** (Credential Manager
  `firebase_refresh_token`, settings `firebase_uid/email`; token's user_id must match), heartbeat `nova/<uid>/pc`
  every 30 s, SSE listener on `inbox` (requests ≤ 10 min old; others dropped), progress + reply in `outbox`
  (`agents` = which Nova agents worked), Allow/Deny via `confirm/<id>/answer`. No port opened on the PC.
  Gotcha: `requests.iter_lines()` buffers 512 bytes → Firebase's small SSE events never arrived → `chunk_size=1`.
- Login page now also hands `uid` + `refresh_token` to the desktop app; first login links automatically,
  Accounts › "Use Nova everywhere" › **Link my account** for an existing install (opens /login, polls).
- Controller: `submit(..., relay=id)` like WhatsApp/Telegram: reply, confirm and tool progress go back through the relay;
  sources "web" / "phone"; prompt knows `[web]`.
- **Website**: watches `nova/<uid>/pc` (fresh < 100 s, re-judged every 15 s); when online, text questions go to the PC
  (`askPc`: inbox → outbox, status shown live, confirm() dialog for Allow/Deny); badge "💻 Using Nova on your PC";
  every answer labelled "💻 Nova on your PC · <agents>" or "🌐 Website Nova (Gemini) · <tools>" (owner asked
  "which agent"). Attachments/pictures still answered by the website itself.
- Verified end to end with a temporary account (deleted): badge shown, question reached a relay on this PC, Allow/Deny
  dialog appeared on the website and the answer returned in 8-10 s. `tests/test_relay.py` (6) → 255 passed.
- **Not done yet (phase 2): the phone app** still uses its own brain; next: phone sends to the PC when it's online and
  the PC can run phone actions (torch, calls…) through the relay. Owner must click **Link my account** on the PC once,
  using the same login as the website/phone.

### 2026-10-17 — "Can Nova do everything ChatGPT/Gemini does?" → owner chose: Deep Research, live voice, better pictures + Canvas, phone = PC brain
- **Deep Research** (`nova/core/research.py`, tool `deep_research` in Assistant builtins → `Assistant.research`):
  plan 4-6 queries (model, JSON) → search each (parallel) → round-robin de-duplicated results → read up to 14 pages
  (`page_text`: paragraph/list/heading text, 3000 chars) → strong-model report with [n] citations, comparison tables,
  "don't let one source dominate" → Sources list appended → `Documents\Nova Research\<topic> <date>.md` + `.docx`
  (new dep **python-docx**; small markdown→Word converter with headings, lists, bold, tables). The Word file is
  attached (shown on the PC, sent on WhatsApp/Telegram); progress on the status line and through the relay.
  Live: "best electric scooters under ₹1.5 lakh" → 13 models, 14 sources cited, ~77 s.
- **Found while testing: Bing answers scripted searches with junk after heavy use** ("Area 51", ChatGPT, a Rajasthan
  govt site for an EV query) → `live.search()` = **DuckDuckGo via r.jina.ai first**, Bing fallback filtered by
  `_on_topic` (≥2 query words in title/snippet). search_web and research both use it. Regression tests.
- Filenames keep dots ("1.5 lakh"; Path.with_suffix would cut there) and are cut at a word boundary.
- Tests: `tests/test_research.py` (4) + search regression → 260 passed.
- **Phone = PC brain** (2026-10-17): Kotlin `PcRelay.kt` — `NovaBrain.ask` (typed + "Hey Nova" voice) first asks Nova
  on the PC when it's online (Firebase user's ID token via native FirebaseAuth; heartbeat < 100 s, cached 20 s;
  attachments/photos stay on the phone brain), follows `outbox` status, answers Allow/Deny with the phone's UI, and
  while waiting runs `nova/<uid>/phone/<id>` commands with its own PhoneTools (only tools this build offers).
  Falls back to the phone brain on any failure. Setting "Use Nova on my PC when it's on" (default on).
  module build.gradle + `firebase-auth` (BOM 34.18.0).
- PC: `relay.phone_command()` (unique ids; Firebase deletes children) + tool **`phone_action`**
  (`nova/agents/phone_hands.py`: flashlight, alarm, timer, reminder, open app, volume, navigate, play, WhatsApp,
  contacts, battery, call/SMS on the full build, calendar), available when the relay is linked; `relay.ACTIVE`.
  Limit: phone actions run only while the phone app is waiting for a PC answer or open — not from WhatsApp with
  the app closed (later: keep a listener in the wake service).
- Tests 262 passed. Phone APK building (EAS preview).
- **Live voice on the PC** (`nova/voice/live.py`, Gemini Live): mic 16 kHz PCM streamed with
  `send_realtime_input`, native-audio voice (24 kHz) played as it arrives, `interrupted` flushes playback (barge-in),
  Nova's own voice gated out of the mic while speaking unless the user is louder (4× noise floor). 56 tools from
  LIVE_AGENTS (no terminal/mouse) + `end_live_conversation`; tool calls go through `Assistant._execute` (permissions,
  Allow/Deny, action log). Transcripts of both sides go into the chat. Models: gemini-2.5-flash-native-audio-latest,
  fallback gemini-3.1-flash-live-preview (both verified with the owner's key; native audio answered "33.1°C in Pune"
  via get_weather). Start: say/type "live mode" (LIVE_WORDS, local only), Home › 🎙️ Live talk, tray › Live
  conversation; stop: "stop live mode"/"bye", tray again, Ctrl+Alt+X. The "Hey Nova" engine is shut down during
  a live session and restarted after. Phone live voice: not built yet.
- Phone build 112edbc0 failed: `firebase-auth 24.2.0` has Kotlin 2.3 metadata, project uses 2.1 →
  `-Xskip-metadata-version-check` for the module. Gotcha: EAS logs are brotli (`curl --compressed`).
- Tests: `tests/test_live_voice.py` → 264 passed.
- **Better pictures**: Google image models = 0 free quota (429) on the owner's key; Pollinations anonymous now only
  serves `sana`. → `images.enhance_prompt()` (gemini-flash-lite rewrites short requests into a 50-90-word art prompt,
  skipped for long prompts / on failure) before every backend. Owner chose to add a free **Hugging Face** key for
  FLUX (owner creates + pastes it; Nova's `_huggingface` backend already exists).
- **Canvas (website)**: side editor panel (`#canvas`, textarea, title, Copy/Download/Close; full-screen on phones);
  tools `open_canvas(title, content, kind, language)` / `update_canvas(content, title?)`; open canvas text is sent
  with every question (≤30k chars); canvas work stays on the website brain (not relayed to the PC); saved per chat.
  Verified in Edge: 300-word Pune essay opened in the canvas, "make it shorter + monsoon title" revised it in place.
- **Phone build blocked**: EAS free plan has no Android builds left until 1 Nov 2026. Owner chose to build on this
  PC → downloading JDK 17 + Android cmdline-tools to **D:\AndroidBuild** (SDK 36, build-tools 36.0.0, NDK 27.1.12297006
  needed; Gradle/maven caches also on D:).
- check_all caught: (1) the image test counted web calls and the new prompt enhancer added one (and would use the
  real Gemini key) → conftest `no_prompt_enhancement` autouse + own enhancer test; (2) phone lint: a native function
  named `usePc()` is treated as a React Hook → renamed `pcBrainEnabled()`. 266 passed; tsc + lint clean.
- Owner asked for Gemini/GPT image generators: both backends already exist (`_gemini`, `_openai` gpt-image-1, used in
  AI-key order) but need paid access — Gemini key has 0 image quota (enable billing in AI Studio) / OpenAI needs a
  key with credit. Owner to decide; Hugging Face no longer needed if they do.
- Android SDK on D:\AndroidBuild: JDK 17.0.20.1, cmdline-tools 9862592, licenses accepted (owner OK), CMake 3.22.1
  installed, NDK 27.1 downloading.
- **Phone APK built locally** (EAS free builds used up): `npx expo prebuild -p android --clean` (android/ is
  git-ignored; prebuild's package.json script change reverted), release signing from env (`NOVA_KS_*`, read from
  mobile/credentials.json by `tools/build_phone_local.py`; never written to files), arm64-v8a only, Gradle home on
  D:\AndroidBuild\gradle-home, hotspot-friendly timeouts/retries in android/gradle.properties. First run failed on
  downloads (TLS handshake cut, read timeouts), second run BUILD OK (~65 MB). Signed SHA-1 90:78:D9… (same key).
  Copied to Desktop\Nova-phone-2026-10-17.apk; phone not connected yet → install via adb when plugged in.
  Rebuild later: `.venv\Scripts\python tools\build_phone_local.py` (re-run prebuild + signing patch if android/ is wiped).

## Session 7 — 2026-10-18
- Owner asked how to improve picture quality → chose a **free NVIDIA key** (build.nvidia.com, no card). NVIDIA
  backend now tries **FLUX.1-dev** first (30 steps, cfg 3.5), then FLUX.1-schnell, then SD3-medium; 404/422 or a
  busy FLUX.1-dev fall through. Endpoints verified live (401 without key). Owner pastes the nvapi- key in Settings ›
  AI keys (it also becomes a backup chat provider). Tests updated (20 image tests pass).
- Owner: "replace the whole brain with NVIDIA NIMs, best model?" → found Nova's NVIDIA list (llama-3.3/3.1) is
  **retired** from build.nvidia.com (public /v1/models, 81 models). New order: z-ai/glm-5.3-flash,
  deepseek-ai/deepseek-v4.1-flash, moonshotai/kimi-k2.6, z-ai/glm-5.3, nvidia/nemotron-3.5-super-vl-120b-a12b,
  openai/gpt-oss-20b; smart routing sends hard/agent requests to `nvidia_strong_model` = kimi-k2.6. Not yet measured
  with a real key (owner hasn't pasted it) → benchmark speed + tool calling once it's in, then fix the order.
  Gemini still used for: cloud speech-to-text (or local Whisper), live voice (Gemini Live), prompt enhancement,
  phone/website when the PC is off. 268 passed.

## Session 9 — 2026-10-22 → 2026-10-23

- Owner: "do progressive commits, don't include co-authored by Claude" → everything built since the repo-setup
  commit went up as **11 feature commits** (AI keys, live answers + agent + research, Hermes, WhatsApp + relay,
  live voice, JARVIS, desktop wiring, phone, web, docs) and was **pushed to github.com/vipulnanaware8/nova**
  (private, first push, `main` now tracks origin). The Expo module's Gradle cache/build output was committed by
  mistake in the first commit → untracked and git-ignored. No co-author trailer, ever (saved as a memory).
- Owner: "face lock app in my PC, use in this Nova to unlock PC". Checked the machine: **no face-unlock app
  installed** (the registry's `FaceCredentialProvider` is Microsoft's own Hello Face, unavailable without an IR
  camera), **no C++ compiler** (no Visual Studio / MSVC). Windows only lets its own lock screen sign you in - the
  lock screen runs on the Winlogon secure desktop, which no normal app may touch - so the supported route is a
  **credential provider COM DLL** (C++, admin install, stores the Windows password, and a non-IR webcam has no
  liveness check → a photo would unlock the PC). Not built: security downgrade, and not compilable here.
  Alternatives offered: face curtain (chosen), keep the fingerprint (set up 2026-10-20), or Rohos Face Logon.
- **Face curtain** (`nova/ui/curtain.py`, `camera_curtain`, `curtain_lock_after_min` 10): instead of locking
  Windows when the owner walks away, Nova covers every monitor with a dark full-screen cover (breathing rings,
  clock, status line) and **lifts it by itself when the camera sees the owner** - the "face unlock" feel without
  touching Windows credentials. After `curtain_lock_after_min` still away → hands over to the real Windows lock
  screen (fingerprint). Honest limit, told to the owner: it is privacy, not security (Ctrl+Alt+Del gets past it).
  Escape hatches so a dark room or a busy camera can never trap the user: **Esc or a click** dismisses it
  (`Sentry.dismiss_curtain` then marks the owner present so it doesn't pop straight back), and the camera guard
  lifts it after `BLIND_LIFT_S` (30 s) of unreadable camera.
- `sentry.observe()` gained `curtain` / `curtain_lock_s` and the actions **curtain / uncurtain**; `Presence`
  gained `curtained` / `blind_since`. Windows' own lock screen clears the curtain flag; a stranger's face never
  lifts it (needs enrolment - owner still declines, so today any face lifts it); the curtain's own full-screen
  window is excluded from the "don't lock during a film" check. Gestures stand down while the curtain is up
  (`_gesture_active`), otherwise the gesture watcher would hold the camera and the curtain could never lift.
- Tests: 7 new curtain tests in `tests/test_jarvis.py` (hide/lift, stranger, hand-over to Windows lock, blind
  camera, Win+L, curtain off, Esc) → **316 passed**; curtain rendered off-screen; Nova restarted via
  `Open Nova.bat`; check_all all pass.
- Guardian proved itself in real use today: warned "Memory has been at 97% … chrome.exe (2.1 GB)" and reported
  the internet dropping and coming back.

### 2026-10-25 → 27 — phone app like ChatGPT/Gemini, then one "Nova HUD" look everywhere

- Owner: "is my phone Nova like all features from Gemini and ChatGPT, and UI too, with no bug?" Answered
  honestly from the code: ahead on the wake word, 26 phone actions and the PC relay; **behind on five things**
  - no streaming, no markdown, one endless chat, no message buttons, no live voice. And nothing had ever run on
  a real phone, so "no bug" could not be claimed. Owner chose to close four of the five, and a full test pass.
- **Streaming** (`Gemini.generateStreaming`): `streamGenerateContent?alt=sse`, text handed to `onChunk` as the
  model writes it, then reassembled into the ordinary generateContent shape so `NovaBrain` (and tool calls) parse
  it unchanged; falls back to the plain call if streaming fails anywhere, and refuses to restart an answer that
  is already half on screen. `NovaBrain.Ui.chunk()` → `AppBridge.emit("chunk")` → the app grows the message.
- **Markdown** (`mobile/src/markdown.tsx`, hand-written, no new npm package): headings, bold/italic, inline code,
  bullet and numbered lists, quotes, links, tables, and code blocks with a Copy button (clipboard through a new
  native `copyText`, so expo-clipboard isn't needed). `parseBlocks`/`parseSpans` are unit-tested through node.
- **Chat list** (`mobile/src/chats.ts`): separate conversations in one JSON file (SecureStore is for small
  secrets), titled from the first question, drawer with New / switch / delete, 60 chats × 200 messages.
- **Message actions**: Copy, Retry, Share (RN `Share`), ⚑ Report under every answer; long-press your own message
  to edit it; a red Stop button replaces the mic while an answer is being written (native `cancel`).
- Caught by the tools, not by me: the linter rejected setting state inside the chat-saving effect (restructured so
  the effect only writes the file, the list is a `useMemo`), and a test of mine was silently broken because a
  Python string turned `\n` into a real newline inside the JS snippet (raw string; node needs a `.ts` *file* to
  strip types, `node -e` won't).
- **A regression I caused**: `expo prebuild --clean` wipes `reactNativeArchitectures`, so the APK built every
  architecture and **doubled to 127 MB**. `tools/build_phone_local.py` now restores it with the signing config;
  regression test. Rebuilt at 61 MB.
- Owner: "change UI, make it more advanced, next gen" → chose **all three surfaces, glowing dark sci-fi, rich but
  purposeful motion**. Built one **Nova HUD** design language: deep blue-black `#04070f`, panels edged in cyan
  light, a cyan `#5ad2ff` → violet `#8b7cff` accent, a 46 px grid and two soft lights behind everything, and
  Nova's replies with a lit left edge. "Daylight" keeps the same design with a darker accent (`#0a84d8`) for
  sunlight. Carried into `nova/ui/theme.py` (+ a `paintEvent` on the main window for the grid and glows),
  `mobile/src/theme.ts` and `ui.tsx` (the drifting pastel blobs became the grid and two lights), and the
  website's CSS variables (grid via two repeating gradients, so it costs nothing).
  Checked by rendering: PC off-screen, website in Edge via Playwright in both schemes - which caught dark text on
  a mid-blue button in daylight (`--on-accent`).
- 326 desktop tests pass; phone typecheck + lint clean; Nova restarted. Phone APK with the new look:
  `Desktop\Nova-phone-hud.apk` (61 MB). **Website not deployed yet - waiting for the owner's go-ahead.**
- **Still not done: nothing has run on a real phone.** The owner's Samsung has never appeared in `adb devices`
  (needs Auto Blocker off, Developer options → USB debugging, then Allow). The full test pass is outstanding.

### 2026-10-23 — "want to launch it ASAP" (phone app)

- Owner chose **both paths**: share the APK now, prepare Google Play in parallel.
- Checked and confirmed the **14-day / 12-tester closed test still applies in 2026** to personal developer
  accounts created after 13 Nov 2023 (organisation accounts with a D-U-N-S number are exempt). So Play
  production is ~3 weeks away at best, and the $25 account + ID check is the critical path - owner only.
- **Both builds made locally** (EAS free builds are used up): `Nova-phone-2026-10-23.apk` (full, 61.8 MB) and
  `Nova-play-2026-10-23.aab` (play, 88.8 MB), both on the Desktop. Verified: signed with the registered upload
  key (SHA-1 `9078d985…`, CN=Nova Assistant), and the Play bundle really does drop SEND_SMS / READ_SMS /
  CALL_PHONE / battery-optimisation / full-screen-intent while keeping the microphone and overlay.
- `tools/build_phone_local.py` now **re-applies everything `expo prebuild --clean` wipes** (release signing
  config, hotspot Gradle timeouts) and honours `NOVA_FLAVOR` at prebuild time, so `--prebuild` + `bundleRelease`
  produces a correct Play bundle. Before this the signing patch was manual and a prebuild silently left the
  release build signed with the debug key.
- **`store/listing.md` rewritten**: it still described a PC companion app that required Windows and promised
  SMS, calls and Gmail - all absent from the Play build, which would fail review. Now describes the standalone
  assistant (wake word, phone actions, live info, memory) with the PC as optional, real support/privacy/deletion
  URLs, Hindi translation, and lengths checked against Play's limits. Regression tests in `tests/test_website.py`.
- Still to do: phone screenshots (2-8, needs the phone connected), the $25 Play account, 12 testers, and the
  microphone foreground-service demo video for review (script in `store/play-console.md`).

### 2026-10-23 — "by face I need to open Win"

**Scope (owner, 2026-10-23): everything about faces and the camera is PC-only.** No face recognition, camera
guard, curtain or face unlock on the phone app or the website - they stay a normal assistant. Verified: nothing
under `mobile/` or `web/` mentions curtain / sentry / intruder / face login; it all lives in `nova/core/sentry.py`,
`nova/ui/curtain.py`, `nova/core/guardian.py` and the desktop UI.

- Owner insisted on unlocking **Windows itself** with their face. Checked the hardware properly instead of
  repeating the earlier answer: the built-in webcam is a Realtek `VID_0BDA&PID_5583` with only two interfaces
  (MI_00 camera, MI_02 firmware), **no IR / depth device anywhere**, no face identity in WinBio, no third-party
  face-login app, and **no C++ compiler** (no Visual Studio / MSVC). Windows Hello Face takes only an IR camera,
  and the lock screen lives on the Winlogon secure desktop, so no ordinary program can sign the user in.
  Options given: IR webcam (~₹5,000-9,000, real Hello), **Rohos Face Logon free** (chosen), or keep fingerprint.
- **Rohos**: `https://www.rohos.com/rohos_face_logon_free.exe` (HTTPS works), 5.14 MB, v4.0, **built 22 Aug 2021**
  (lists Windows XP-10, not 11). Verified before handing it over: Authenticode **Valid**, signed by *SafeJKA SRL*,
  properly timestamped; Defender scan clean. Downloaded to the scratchpad only - **the owner installs it and types
  their own password**; told them the three risks (2021 login plug-in on a 2026 Windows, photo spoofing, it stores
  the Windows password) and the recovery route (restore point, Safe Mode → uninstall, fingerprint/PIN still work).
  Not yet installed by the owner.
- **Nova stands aside for it** (`sentry.face_login_app()`): when a face-login program is installed (Rohos, Luxand,
  Blink!, KeyLemon…), Nova stops using the webcam while the PC is locked, because only one program can hold the
  camera. Detected from the uninstall registry, cached a minute; Microsoft's own `FaceCredentialProvider` is not
  matched (it needs IR and is unavailable here).
- Owner: "don't always show this, make a shortcut" (the HUD corner widget) → `hud_widget` now **off by default**,
  new hotkey **Ctrl+Alt+W** (`hotkey_hud_widget`) plus a checkable tray item "Status widget"; toggling by hotkey,
  tray or right-click saves the choice. Turned off on the owner's PC. Hotkey hints added to the Settings page.
- **Two native crashes investigated** (0xC0000409 on 10-20, **0xC0000374 heap corruption in ntdll** on 10-23,
  both seconds after guardian activity; the supervisor restarted Nova each time). Cause: COM objects created on a
  worker thread and freed by Python's GC on another thread - Windows had already been logging
  "exception releasing IUnknown" from that code. Fixes:
  - `guardian.usb_devices()` **no longer uses WMI/COM**: it reads `HKLM\SYSTEM\CurrentControlSet\Enum\USB`
    (0.00 s vs 0.72 s, better names). Semantics change to "a device never seen before", so the snapshot moved to
    kv `guardian_usb2` and re-seeds silently.
  - `gestures.media_playing()` now **keeps the per-app meters** (rebuilt every 5 s) and calls `CoInitialize()`
    once per thread instead of on every check, a few times a second.
  - Gotcha: the device-level `IAudioMeterInformation` reads **0.0 on this Realtek endpoint** even while audio
    plays, so the per-session meters are the only ones that work here; and a test that played the sound from the
    test process itself always said "not playing", because Nova deliberately ignores its own audio.
- Tests: 5 curtain/widget/crash tests added → **322 passed** (`tests/test_jarvis.py` 34, `test_jarvis2.py` 18);
  Nova restarted via `Open Nova.bat`; check_all all pass (one run failed only on DNS while the hotspot dropped).

## Session 8 — 2026-10-20

- WhatsApp permanent (System-user, never expires) token verified: webhook live after restarts, deliveries arriving.
  Bug fixed: cloudflared error lines mention `https://api.trycloudflare.com`, which was taken as the tunnel
  (webhook ~70 s late) → `whatsapp_bot.TUNNEL_URL` skips `api.`; regression test.
- Owner asked "JARVIS features compared to Nova" → chose: camera presence + intruder, HUD full screen + corner
  widget, guardian (health, internet, security, phone alerts), **British female butler** persona.
- **Guardian** (`nova/core/guardian.py`): 5 s loop; CPU ≥90 % / RAM ≥95 % for 3 min (names the hungriest app,
  processes summed per app), drive < 5 GB / 5 %, foreground app hung 10 s, internet down (2 misses) / back
  ("down for N minutes"), never-seen USB VID/PID (known list in kv), new Run-key / Startup-folder entry (snapshot
  in kv, Nova's own ignored), Defender events 1116/1006/1015 (win32evtlog, readable without admin). The Security
  log (failed logins) needs admin → not possible; the camera covers strangers. Cooldowns per warning; serious ones
  → WhatsApp + Telegram (`Controller._send_phone`). Tools `pc_health_report`, `show_hud`.
- **Camera guard** (`nova/core/sentry.py`): opencv-python + YuNet/SFace models (`%APPDATA%\Nova\models`,
  from opencv_zoo with the owner's OK). Webcam opened for a moment every 4 s (8 s when locked; DSHOW, ~2 s).
  Owner face = SFace vectors DPAPI-encrypted (`face_owner`), match ≥ 0.40. Logic in pure `observe()`: welcome back
  after ≥ 5 min away; lock when no face AND no input for `camera_away_s` (90 s), never during a full-screen app;
  intruder = big unknown face, owner not in view, PC in use or locked, 2 checks in a row → photo in
  `%APPDATA%\Nova\intruders` + WhatsApp/Telegram photo, silent on the PC, 10 min cooldown.
  Settings › My face: Set up (8 s, ≥ 5 samples) / Forget. Without a face profile any face counts as the owner.
- **HUD** (`nova/ui/hud.py`): full-screen overlay (rings pulse with Nova's voice, CPU/memory/disk/battery gauges,
  network, internet/camera/AI, weather, reminders, guardian warnings, headlines) on Ctrl+Alt+H, tray, "show HUD" /
  "JARVIS mode" (`HUD_WORDS`, no model call) or the model; corner widget top-right (drag, double-click = HUD,
  right-click hide). Rendered off-screen and checked.
- **Persona** `butler` (witty British, JARVIS-style, addresses the user by `user_title` or name); this PC set to
  butler + en-GB-SoniaNeural.
- **Speed** (`nova/core/speed.py`): per-AI answer time (EMA; failure = 30 s; forgotten after 30 min). A new
  conversation starts on a faster saved AI only when the first has been > 8 s and another ≥ 2× faster (unmeasured
  ones probed in the background); otherwise the owner's order (NVIDIA first). Setting `auto_fastest`.
- Bug: settings.json saved by PowerShell (UTF-8 BOM) crashed Nova at start → `Settings.load` reads utf-8-sig; test.
- New dep `opencv-python`. Tests `tests/test_jarvis.py` (22) → 291 passed; Nova restarted via `Open Nova.bat`;
  check_all all pass.
- Note: `stt_model` is "medium" in the owner's settings (the Whisper fallback loads ~1.5 GB on this low-RAM PC).
- Owner: no face recognition (camera guard = any face). Windows Hello Face impossible (no IR camera); owner set up
  fingerprint. Face set-up shortcuts added anyway (tray, "set up my face" → `FACE_WORDS`).
- Owner: "JARVIS features are for the PC, keep the phone normal" → phone/website unchanged. Then chose all four:
- **Morning briefing fix**: `proactive.briefing_facts()` gathers real data (calendar if linked, important mail,
  today's reminders, weather, headlines, PC problems) and `briefing_prompt()` says "only these facts, no
  placeholders"; unlinked accounts are simply left out. `important_mail()` shared with the mail alerts.
- **Butler nudges** (`butler_nudges`, `break_after_min` 120): break after 2 h without a 5-min pause (once per
  stretch), meeting within 30 min + battery ≤ 40 % unplugged, still working 01:00-04:00 (once a night).
- **Direct smart home** (`nova/agents/smartdevices.py`): Tuya OpenAPI client (HMAC-SHA256 signing, token cache,
  `/v1.0/iot-01/associated-users/devices`, data-point commands: switch, brightness v1/v2, colour, temperature,
  fan speed) + Home Assistant REST (`/api/states`, `/api/services`). Tools `list_smart_devices`, `control_device`
  (name matching: exact → words → category → fuzzy; "all lights"); nothing found → spoken to Alexa as before.
  Accounts › Smart home (Tuya data centre/Access ID/Secret, HA URL/token; secrets in Credential Manager). Not tried
  with real credentials yet (owner has Tuya/Smart Life + HA + Alexa).
- **Gestures** (`nova/core/gestures.py`): opencv_zoo MediaPipe palm detector + hand landmarks (downloaded with the
  owner's OK, ~18 ms/frame). Camera on (8 fps) only while Nova speaks, media plays (pycaw session peak meter) or an
  Allow/Deny card is up; released 3 s later; pauses the camera guard meanwhile. Palm held → stop Nova; wave → media
  play/pause key; thumbs up/down → Allow/Deny (`_confirm_pending`). Pose rules + wave detection unit-tested with
  synthetic landmarks; **not yet verified with a real hand on the webcam**.
- Tests `tests/test_jarvis2.py` (14) → 306 passed; Nova restarted; check_all all pass.
- Gesture fixes after the owner's first tries: a wave that began as a still palm fired "palm" (did nothing with
  only music playing) → palm or wave = play/pause when Nova isn't talking, one-turn wave counts, cooldown 3 s;
  camera clash with the camera guard → retries opening; after a gesture paused the music the camera switched off
  (nothing playing) so it couldn't resume → keeps watching 60 s (`_gesture_paused_until`). **Owner confirmed:
  SUCCESS** (log: palm, wave, thumbs_up recognised on the real webcam).
- Internet outage 16:28-18:21: Nova crashed once at 16:28:16 (pythonw 0xC0000409, "faulting module unknown",
  3 s after net_down; supervisor restarted it) - cause not found, watch for repeats. The restarted Nova couldn't
  open the WhatsApp tunnel and never retried → `_start` failures now retry every 60 s (`RETRY_S`) and log a
  warning instead of an ERROR; regression test. WhatsApp live again 18:33; check_all all pass.

## Session 9 — 2026-12-26

- Repo cloned fresh to `E:\nova` (old copy ran from `D:\AI VOICE ASSISTANT`). Owner: **upgrade first, then install**;
  chose all of: AI models + libraries, speed + stability, pending work, new features; on PC, phone and website.
- **Claude Opus 5.5 → 5.6** (same price; Anthropic keeps requests 30 days). Settings v6 moves saved `claude-opus-5-5`.
  Opus 5.6 returns a 400 when the system prompt or tools change mid-conversation (persona, permissions, linked
  accounts) → `prefix_mismatch_behavior: drop_block`. No `fallbacks` for Haiku. `max_tokens` 64000. Web tools
  `_20260318`. SDK `anthropic>=2.0,<3`. Price table corrected (Opus 4/20, Sonnet 2/10, Haiku 0.10/0.50).
- **Repeated crashes**: `console.log` shows Nova dying again and again from 10-20 to 11-25, mostly 0xC0000374 (heap
  corruption), usually around the gesture watcher, some with OpenCV "Unknown C++ exception". Exact culprit
  (webcam driver or pycaw COM) not proven → both now run in a helper process (`nova/core/camera.py`,
  `camera_worker.py`): a crash or a 20 s hang ends only the helper; 3 crashes in 10 min → camera rests.
  **Not yet tried with the real webcam.**
- `nova.log` never rotated (the supervisor kept it open) → `_OpenPerLine`. Another program answering on port 8765
  logged a traceback every retry → one warning. Stopping speech mid-sentence could start the offline voice → fixed.
- Tests `tests/test_stability.py` (8). Run without installing, using stand-ins for missing packages: 313 passed, 8 failed;
  the same 8 fail on the old code. check_all not run yet (needs the install).

### 2026-12-27 — Particle core + double clap (owner: "UI like particles when I clap", research GitHub first)
- Owner chose: **particle core** look; **double clap wakes Nova**; **PC first**, then website and phone after approval.
- Looked at mgk71231/nova-assistant and akariwill/akari (MIT particle orbs) and scAIentist/jarvis-clap +
  Julian-Ivanov/jarvis-voice-assistant (double clap by loudness only). Code here is our own.
- `nova/ui/particles.py`: 18,000 particles, all motion in the vertex shader; drawn off-screen, read back through two
  pixel buffers (1350×630: 9.2 → 2.7 ms), painted with QPainter (a live QOpenGLWidget would switch the whole translucent
  window to OpenGL). No OpenGL / driver error → the old painted orb. `ClapBurst` = click-through full-screen burst
  (1.5 s, skipped when Windows animation effects are off). `VoiceOrb` uses it everywhere (Home, floating orb, login).
- The orb timer ran at 30 fps even when hidden → runs only while visible; 60 fps active, 30 idle, 15 behind other windows.
- `nova/voice/claps.py`: jump + high-frequency share + fast decay + lone pair 0.14-0.65 s apart. Ignored while Nova speaks
  or works. Synthetic sounds: 300/300 double claps in a quiet room, 253/300 in a loud one; 0 false alarms on single claps,
  applause, knocks, typing, coughs, a beat (300 each) and 279 s of Windows voices. **Not yet tried with the real mic.**
- Home page redone (core, greeting, "Ask Nova anything" box). Settings: "Clap twice to wake Nova", "Particle core".
- Tests: old copy's venv (`D:\AI VOICE ASSISTANT\.venv`) runs this code without installing (own APPDATA) → desktop
  340 passed, 3 skipped; server 12 passed. The 8 failures noted above were only missing packages. Not run yet:
  check_all, `Open Nova.bat` launch.

### 2026-12-27 — Space glass look on all PC pages (owner: "I want to change appearance of Nova")
- Owner chose: **dark space glass**, keep the particle core, **cyan and blue**, scope **all pages match**. Not chosen (offered
  again later): Settings in groups + search, particle core in the full-screen HUD, restyled pop-ups/widget.
- Owner asked which drive: install goes to **E:\nova**, still after the upgrade; keep pip's temporary files off C: (11 GB free).
- `theme.py`: new dark + light palettes (`accent_text`, `sidebar`), accent #2a6ff0; `theme.palette()` = colours in use.
  `widgets.SpaceBackground` (MainWindow's base) paints gradient + stars once per size/theme. `icons.py`: line icons drawn as
  SVG in the theme's colour (`IconButton`, `IconLabel`), no emoji left in the main window. Pages share one heading
  (`NavTabs.addTab(..., subtitle)`). Home: smaller Today card; "Good evening" until 4 am.
- Settings v6 also moves theme "system" → "dark" once. Pop-ups only take the new colours.
- Every page rendered in both themes with sample data (`tests/test_look.py`); real app launch still waits for the install.

### 2026-12-27 — "The previous install sometimes hung my PC"
- **Found (old logs + Windows event log, read only):** memory 95-100 % about 25 times 17-25 Nov, `dwm.exe` not responding
  twice. 15.5 GB PC, Chrome often 2-5 GB. Nova's likely share: Whisper `medium` loaded at every start (live settings are
  `stt_engine` local, `stt_model` medium), 7 plug-ins starting at once, webcam opened every 4 s, and the `keyboard`
  package's hook, which makes every key press in Windows wait for Nova (likely, not proven).
- **Not Nova:** Windows logged `wlanext.exe` (Wi-Fi driver helper, Intel AX211) holding 13-14.5 GB on 20 and 22 Dec, when
  Nova hadn't run since 25 Nov → looks like a leak in the Wi-Fi driver. Owner: update the Intel Wi-Fi driver.
- **Fixed:** `core/hotkeys.py` (Windows RegisterHotKey instead of the hook; a key another program owns moves to
  Ctrl+Alt+same key: OneNote has Win+Alt+N → Nova uses Ctrl+Alt+N); Whisper opens from disk without an internet check,
  takes a smaller downloaded model when memory is short, isn't preloaded when tight, unloads after 10 idle minutes when
  tight (`core/load.py`); plug-ins start one by one; webcam off while the owner types (no face profile); gestures off
  when memory is tight; camera helper at low priority; Nova never offers to close / closes Windows' own processes;
  memory warnings count memory moved to disk, so leaks show.
- **Mistake found:** an earlier test run on 26 Dec upgraded the owner's live `settings.json` to version 6 (tests didn't isolate
  it). Now they do (`conftest.py`). The briefing test also only passed in India's time zone → fixed.
- Tests `tests/test_freeze.py`. Not yet tried in the running app (needs the install).

### 2026-12-27 — No tone when Nova wakes (owner: "sounds like a notification, I don't want that")
- Removed both tones (start of listening, and "heard you" after the command) for "Hey Nova", double clap and the Talk
  hotkey; the orb shows listening instead. `tts.chime` is gone. Regression test `test_waking_nova_makes_no_sound`.
- Nova now runs from `E:\nova` (seen 2026-12-27 09:52). C: had only 3.6 GB free (guardian warning).

### 2026-12-27 — Packages updated, installed on E:
- **All Python packages on current versions**, each with an upper limit (`requirements.txt`). google-genai 3 defaults to API v1,
  where the `-latest` models and live voice don't exist, and raises httpx2 errors → `core/gemini_client.py` opens every
  client (v1beta). `pypdf` and `qrcode` were missing from the requirements. Real Gemini key: text and Live connect.
- **AI model lists refreshed** (`aikeys.py`): Groq's Llama 3.3 and DeepSeek's `deepseek-chat` were retired this summer.
- **Phone:** Expo 58 / RN 0.88 / Firebase 27; typecheck, lint, expo-doctor 20/20 and the JS bundle pass. APK not built.
- **GitHub was 15 commits behind the D: copy** (face curtain, phone chat, HUD look, two crash fixes). The upgrade had been
  based on GitHub → merged. PC keeps today's space glass look; pyttsx3 is gone (its shared engine was the heap crash).
  Audio meters now live in the camera helper process. The live website already had the HUD look.
- **Memory:** Nova reserved 3.8 GB. Intel MKL takes 1.9 GB when Whisper opens and OpenBLAS 0.7 GB → `CT2_USE_MKL=0`,
  `OPENBLAS_NUM_THREADS=1` in `__main__.py` (same speed).
- Autostart, Desktop and Start-menu shortcuts point to E:. Backup of the app data: `E:\nova_backup_2026-12-27`.
- Gotcha: two Claude sessions worked in this folder at once and one overwrote the other's edits (restored). Check
  `git status` before copying files over.

### 2026-12-27 — New name for Nova (owner: launch publicly and make a trademark)
- "Nova" is crowded (AI Chatbot - Nova, Amazon Nova, Nova Voice). Owner is choosing from web-searched names; a web search is
  not a trademark search → check IP India + Google Play before renaming. No code changed yet.
- The rename touches: PC, phone, website and store text, Android package + Firebase app, web address, and the wake phrase
  (none of the made-up names tried are in the Vosk vocabulary). Keep the settings folder and saved-key names so nothing is lost.
- check_all after the merge: desktop 425 passed, 1 skipped, server 12, phone typecheck + lint clean. Two FAILs left: the website
  isn't deployed (waiting for the owner) and the 10:08 crash (pending item C).
- Committed in groups (no co-author trailer, owner's rule) and pushed with the 15 older commits.

### 2026-12-27 — The 10:07 crash found and fixed (owner: "find the crash cause first")
- Windows keeps full crash dumps in `%LOCALAPPDATA%\CrashDumps` (`pythonw.exe.<pid>.dmp`); no debugger needed, the Python
  package `minidump`/`pefile` plus a small script reads the stacks. **Look there first after any native crash.**
- Dump: the window (Qt) thread died in `Pa_StopStream` → `waveOutReset`, 11 s after Nova began a reply. `TextToSpeech.stop()`
  called `sd.stop()` from the thread that interrupts while the speaking thread stopped and closed the same hidden stream
  → freed memory. This code is as old as the project, so it may also explain some older crashes (not proven: no dumps of them).
- Reproduced with silent audio: a bare play/stop race crashed 3 of 3 runs, the old class 1 of 2.
- Fix (`voice/tts.py`): each sentence has its own stream that only the speaking thread opens and closes; `stop()` only sets a
  flag (silence follows within ~50 ms). New class: 3 of 3 runs, about 1,000 interrupted replies, no crash. Regression test in
  `test_stability.py`.
