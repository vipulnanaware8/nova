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
| Skipped by owner | backup/restore, Windows installer, cross-device sync, call subtitles, Teams chat, Gemini web search |

**Live configuration on the owner's PC (2026-10-10):** provider = Gemini (`gemini-flash-lite-latest`), only a Gemini
key saved (no Anthropic key), instant commands on, **speech recognition = cloud (Gemini) with local Whisper
`small` fallback**, end-of-speech pause 0.7 s, Nova auto-starts via `Open Nova.bat`.

**Size (2026-10-10):** ~10,400 lines of application code (desktop Python 8,463 in 59 files, server 423,
phone TS 999, Kotlin 292, config/tools 187), ~1,240 lines of tests, ~1,050 lines of docs.

**Tests (2026-10-15):** `tools\check_all.py` all pass; desktop `161 passed` (`.venv\Scripts\python -m pytest tests`), server `12 passed`
(`cd server; ..\.venv\Scripts\python -m pytest tests`), mobile `npx tsc --noEmit` + `npx expo lint` clean.

### Pending / next steps
1. Owner: try the website and the phone app (log in with Google), tell how it feels.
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

