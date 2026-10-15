# NOVA — Personal AI Voice Assistant for PC & Devices

> **Software Requirements Specification (SRS) — v0.3**
> Status: **Approved scope** — core (§8) and Competitive Edge (§9) confirmed 2026-10-08.
> **Phases 1–4 built** — see [docs/SETUP.md](docs/SETUP.md) to install and run.

---

## 1. Introduction

### 1.1 Purpose
NOVA is an "Alexa for your PC": an AI assistant you can **speak or type** to. It runs quietly in the background, wakes on a hotword or hotkey, understands natural language, and **gets things done** on your computer, your phone, and your Google / Microsoft accounts through specialised **agents**.

### 1.2 Scope
- **Platforms:** Windows 10/11 desktop **and** Android phone (built in parallel), with cloud sync between them.
- **Cloud integrations:** Google (Gmail, Calendar, Drive, Docs, YouTube, Maps), Microsoft (Outlook, Teams, OneDrive, To Do, Office files), plus any tool reachable through **MCP plug-ins**.
- **AI brain:** Claude (Anthropic API) with tool use; local model (Ollama) for offline mode.
- **Languages:** English, Hindi, Marathi, Hinglish.

### 1.3 Important note on "works even when the app is off"
No program can run while it is completely closed. NOVA solves this the way Alexa, Cortana and Siri do:

| Component | What it does | Always running? |
|---|---|---|
| **NOVA Core Service** | Tiny background service, starts with Windows, lives in the system tray, listens for the wake word / hotkey. ~50–100 MB RAM. | ✅ Yes (auto-start at boot) |
| **NOVA App (UI)** | The window with chat history, settings, accounts. | ❌ No — can be closed |

When you "close" NOVA, the window goes away but the Core Service keeps listening. You can still say **"Hey Nova…"** or press **`Win + Alt + N`** to type a command. On Android the same is done with a foreground service.

### 1.4 Definitions
| Term | Meaning |
|---|---|
| Wake word | The phrase that activates listening ("Hey Nova") |
| STT / TTS | Speech-to-Text / Text-to-Speech |
| Agent | A focused module that does one kind of job (e.g. Email Agent) |
| Orchestrator | The "brain" that decides which agent(s) handle a request |
| MCP | Model Context Protocol — open standard for plugging external tools into an AI |
| Linked account | A Google/Microsoft account connected via OAuth |

---

## 2. Overall Description

### 2.1 User workflow
```
 You speak "Hey Nova" ─┐
 You press Win+Alt+N  ─┼─► Core Service ─► STT ─► Orchestrator (Claude) ─► Agent(s) ─► Result
 Phone / trigger fires ┘                                │                               │
                                                        └──── Memory / Profile ◄────────┘
                                                                                        ▼
                                                                    TTS voice reply + orb + popup
```

### 2.2 Example commands
- "Hey Nova, open VS Code and my AI project folder."
- "Read my unread emails from today and summarise them." (Hindi: "आज के ईमेल पढ़ो")
- "Schedule a meeting with Rahul tomorrow at 4 pm on Teams."
- "Send the PDF I downloaded yesterday to Dad on WhatsApp."
- "Turn off the bedroom light."
- "What's on my screen? Help me fix this error."
- "Find my phone." / "Show my phone notifications."
- "Translate this call into English for me."
- "Every Friday at 6 pm, back up my project folder to OneDrive."
- "Paste what I copied 10 minutes ago."
- "Nova, stop!"

### 2.3 Personalisation ("once linked, it just does it")
- **One-time account linking** (OAuth) — no more logins after that.
- **User profile & memory:** name, voice, preferred apps, contact nicknames ("dad", "boss"), work hours, habits.
- **Learns routines:** "Good morning" → weather, calendar, unread mail, open browser.
- **Custom commands / automations** defined in plain language.
- **Voice ID:** responds only to the owner's voice for sensitive actions.

### 2.4 Users
| Role | Description |
|---|---|
| Owner | Primary user, voice-enrolled, full permissions |
| Guest | Unrecognised voice → only harmless commands (music, weather, timers, Q&A) |

### 2.5 Constraints
- Internet needed for Claude and cloud agents; offline mode covers basic commands only.
- Google & Microsoft APIs require registering the app in Google Cloud Console and Azure Portal (free).
- Claude API usage has a per-request cost.
- WhatsApp has no official personal-account API → Messaging Agent uses WhatsApp Desktop/Web automation (Telegram has an official API).

---

## 3. Functional Requirements

### 3.1 Input — Voice & Text
| ID | Requirement | Priority |
|---|---|---|
| IN-1 | Wake word detection ("Hey Nova"), offline, low CPU | Must |
| IN-2 | Global hotkey opens a floating text box anywhere | Must |
| IN-3 | Push-to-talk hotkey | Must |
| IN-4 | Speech-to-Text (cloud Whisper; offline faster-whisper) | Must |
| IN-5 | Languages: English, Hindi, Marathi, Hinglish (auto-detect) | Must |
| IN-6 | Continuous conversation mode (no wake word for follow-ups) | Should |
| IN-7 | Voice ID — speaker verification for owner | Must |

### 3.2 Output
| ID | Requirement | Priority |
|---|---|---|
| OUT-1 | Natural TTS reply in the user's language, selectable voices | Must |
| OUT-2 | Toast notification / floating card with result | Must |
| OUT-3 | Chat history in the app | Must |
| OUT-4 | Animated orb overlay (listening / thinking / speaking states) | Must |

### 3.3 Orchestrator (AI Brain)
| ID | Requirement |
|---|---|
| OR-1 | Understand intent and break multi-step requests into tasks |
| OR-2 | Route each task to the correct agent(s) via Claude tool use |
| OR-3 | Respect agent permission levels (§3.6) and ask before risky actions |
| OR-4 | Use memory/profile for context ("my boss" → stored contact) |
| OR-5 | Fall back to local model when offline (§3.11) |

### 3.4 Agents

#### Core agents
| # | Agent | Capabilities |
|---|---|---|
| 1 | **System Control** | Open/close apps, volume, brightness, Wi-Fi, Bluetooth, lock, sleep, shutdown, screenshots, dark mode |
| 2 | **File** | Search, open, move, rename, zip, delete (confirm), find recent downloads |
| 3 | **Web/Browser** | Web search, open sites, summarise pages |
| 4 | **Google** | Gmail, Calendar, Drive, Docs/Sheets, Contacts, YouTube, Maps |
| 5 | **Microsoft** | Outlook mail & calendar, Teams, OneDrive, To Do, Word/Excel/PowerPoint |
| 6 | **Reminder & Scheduler** | Alarms, timers, recurring reminders, routines |
| 7 | **Knowledge / Q&A** | General questions, explanations, calculations |
| 8 | **Memory** | Stores/recalls personal facts, preferences, notes |
| 9 | **Media** | Play/pause/next on Spotify, YouTube, system media |
| 10 | **Weather & News** | Forecast, headlines, daily briefing |

#### Extended agents (approved)
| # | Agent | Capabilities |
|---|---|---|
| 11 | **Screen Vision** | "What's on my screen?", read text from screen, explain errors, help in any app |
| 12 | **Computer-Use** | Controls mouse/keyboard to complete tasks in apps that have no API |
| 13 | **Messaging** | Send/read WhatsApp & Telegram messages |
| 14 | **Smart Home** | Lights, plugs, AC via Google Home / Alexa / Home Assistant |
| 15 | **Meeting** | Live transcription of Teams/Meet/Zoom, auto meeting notes & action items |
| 16 | **Live Interpreter** | Real-time two-way translation in conversations and calls (EN ↔ HI ↔ MR) |
| 17 | **Clipboard** | Clipboard history, "paste what I copied earlier", search clipboard |
| 18 | **Proactive Alerts** | Speaks up unprompted: upcoming meetings, important emails, low battery, morning briefing |
| 19 | **Automation** | If-this-then-that triggers & scheduled workflows (§3.8) |
| 20 | **Phone Link** | Notification mirroring, find my phone, send files PC ↔ phone, call/SMS from PC |

#### Not included (may revisit later)
Coding, Document Writer, Shopping/Price, Finance, Health, Focus mode, Context awareness ("summarise this"), Ask My Files.

### 3.5 MCP Plug-in Support
| ID | Requirement |
|---|---|
| MCP-1 | NOVA acts as an MCP client and can connect to any MCP server (local or remote) |
| MCP-2 | Settings page to add/remove MCP servers (Notion, GitHub, Slack, Spotify, etc.) |
| MCP-3 | Tools from MCP servers are offered to the Orchestrator like built-in agents |
| MCP-4 | Each MCP server gets its own permission level (§3.6) |

### 3.6 Safety & Control
| ID | Requirement |
|---|---|
| SF-1 | **Kill switch:** "Nova, stop" or `Esc Esc` instantly cancels any running task (critical for Computer-Use) |
| SF-2 | **Permission levels per agent/action:** Safe (auto) · Ask (confirm first) · Blocked |
| SF-3 | Always confirm: deleting files, sending messages/emails, messaging new contacts, shutdown, smart-home locks |
| SF-4 | **Action log** of everything NOVA did, with **undo** where possible (file moves, settings, drafts) |
| SF-5 | **Privacy indicator** on screen whenever mic or screen capture is active |
| SF-6 | Voice ID required for sensitive actions; guests limited to safe commands |

### 3.7 Account Linking
| ID | Requirement |
|---|---|
| AC-1 | "Sign in with Google" via OAuth 2.0 (scopes requested only when needed) |
| AC-2 | "Sign in with Microsoft" via Microsoft Graph OAuth |
| AC-3 | Tokens encrypted in Windows Credential Manager / Android Keystore; auto-refresh |
| AC-4 | One-click unlink / revoke |

### 3.8 Automations
| ID | Requirement |
|---|---|
| AU-1 | Create automations by voice: "When I connect headphones, open Spotify" |
| AU-2 | Triggers: time/schedule, app opened, device connected, Wi-Fi network, email received, phone event, battery level |
| AU-3 | Actions: any agent action or chain of actions |
| AU-4 | List / pause / delete automations in the app |

### 3.9 Multi-Device (Android + Sync)
| ID | Requirement |
|---|---|
| MD-1 | Android app with same wake word, voice, languages and orb |
| MD-2 | Remote PC commands from phone ("Nova, shut down my laptop") |
| MD-3 | Sync memory, reminders, automations and history via cloud backend (end-to-end encrypted) |
| MD-4 | Phone Link features (Agent 20) |
| MD-5 | Android-specific agents: calls, SMS, notifications, alarms |

### 3.10 Settings, Backup & Restore
- Wake word on/off, sensitivity, custom wake word
- Voice, language, speaking speed
- Hotkeys
- Privacy: what gets stored, auto-delete history after N days
- Per-agent enable/disable and permission level
- **Backup/restore:** export profile, memory, routines, automations and settings to an encrypted file or cloud; restore on a new device

### 3.11 Offline Mode
Local STT (faster-whisper) + local LLM (Ollama, e.g. Qwen/Llama) handle system, file, media, clipboard, reminders and smart-home (local Home Assistant) commands when internet is down. Cloud-dependent agents report "offline" gracefully.

---

## 4. Non-Functional Requirements

| Category | Requirement |
|---|---|
| Performance | Wake word → listening < 300 ms; simple command < 2 s; interpreter latency < 1.5 s |
| Resource use | Idle background service < 2% CPU, < 150 MB RAM |
| Reliability | Auto-restart service on crash; start on boot |
| Security | OAuth only (no stored passwords); encrypted tokens & backups; E2E-encrypted sync |
| Privacy | Wake word processed locally; audio sent to cloud only after wake word; screen captured only on request |
| Usability | Fully usable by voice or keyboard |
| Extensibility | New agents and MCP servers added as plug-ins without changing the core |
| Portability | Core in Python; UI shared between desktop and Android |

---

## 5. Architecture & Tech Stack

```
┌──────────────────────── Windows PC ─────────────────────────┐
│  ┌──────────────┐   ┌───────────────────────────────────┐   │
│  │  NOVA UI     │◄─►│  NOVA Core Service (Python)       │   │
│  │ (Tauri+React)│   │  ├─ Wake word + Voice ID          │   │
│  │  + Orb       │   │  ├─ STT / TTS (4 languages)       │   │
│  └──────────────┘   │  ├─ Orchestrator (Claude)         │   │
│   Tray · Hotkeys    │  ├─ Agents + MCP client           │   │
│                     │  ├─ Automation engine             │   │
│                     │  └─ Memory (SQLite + vector DB)   │   │
│                     └───────────────┬───────────────────┘   │
└─────────────────────────────────────┼───────────────────────┘
                                      │ HTTPS / WebSocket
     ┌──────────────┬─────────────────┼─────────────────┬──────────────────┐
     ▼              ▼                 ▼                 ▼                  ▼
 Claude API   Google APIs     Microsoft Graph     MCP servers     NOVA Sync backend
                                                                          │
                                                                          ▼
                                                                 Android app (React Native)
```

| Layer | Choice |
|---|---|
| Core language | Python 3.12 |
| Wake word | openWakeWord (free, offline) |
| Voice ID | SpeechBrain / Resemblyzer speaker embeddings |
| STT | Whisper API / faster-whisper (local) |
| TTS | Edge-TTS (free, supports Hindi & Marathi) / ElevenLabs (premium) |
| LLM | Claude via Anthropic API (tool use + vision); Ollama offline |
| MCP | Official MCP Python SDK |
| PC control | pywin32, pycaw, pyautogui, psutil |
| Google / Microsoft | google-api-python-client / msgraph-sdk |
| Messaging | Telegram Bot API; WhatsApp via desktop automation |
| Smart home | Home Assistant API / Google Home |
| Storage | SQLite + ChromaDB |
| Desktop UI | Tauri + React |
| Android | React Native |
| Sync backend | FastAPI + PostgreSQL + WebSockets |
| Packaging | PyInstaller + Inno Setup installer |

---

## 6. Development Roadmap

| Phase | PC track | Phone / Cloud track |
|---|---|---|
| **1** | Core service, wake word, STT/TTS (4 languages), Orchestrator, System/File/Web/Q&A/Media agents, orb, kill switch, permissions, action log | Sync backend + account system |
| **2** | Google & Microsoft agents, reminders, memory, Voice ID, clipboard, proactive alerts | Android app: voice + chat, remote PC commands |
| **3** | Screen Vision, Computer-Use, Messaging, Smart Home, Meeting, MCP support | Phone Link, Android agents (calls, SMS, notifications) |
| **4** | Automations, Live Interpreter, offline mode, backup/restore, installer | Play Store build, cross-device sync of memory & automations |
| **5** | Real-time voice (CE-1), task board (CE-2), smart routing (CE-9), knowledge graph (CE-16), personality (CE-7) | Device handoff (CE-6), web dashboard (CE-15) |
| **6** | Teach-by-demo (CE-4), self-learning (CE-5), daily journal (CE-10), family profiles (CE-11) | Marketplace (CE-12), developer API (CE-14) |

---

## 7. Prerequisites for the Owner
- Python 3.12 and Node.js installed
- Anthropic API key (console.anthropic.com)
- Phase 2: Google Cloud project + Azure app registration (free; guided setup)
- Phase 3: Telegram bot token; Home Assistant (optional) for smart home
- Android phone with developer mode for testing

---

## 8. Owner Decisions (confirmed 2026-10-08)

| Decision | Choice |
|---|---|
| Extended agents | ✅ Screen Vision, Computer-Use, Messaging, Smart Home, Meeting, Live Interpreter, Clipboard, Proactive Alerts, Automation, Phone Link |
| Platform features | ✅ MCP plug-ins, ✅ Backup/restore, ✅ Safety & control (§3.6) |
| Not included | ❌ Coding, Document Writer, Shopping, Finance, Health, Focus mode, Context awareness, Ask My Files |
| Multi-device | ✅ Android app + cloud sync built **in parallel** with PC |
| LLM | ✅ Claude |
| Offline mode / Voice ID / Orb | ✅ / ✅ / ✅ |
| Languages | ✅ English, Hindi, Marathi, Hinglish |
| Competitive Edge | ✅ Real-time voice, live task board, teach-by-demo, self-learning, device handoff, personality/voice, smart routing + cost cap, daily journal, family profiles, marketplace, developer API, web dashboard, knowledge graph — ❌ background long tasks, emotion-aware, wearables/car |

### Still open (defaults apply unless changed)
1. Assistant name & wake word — default **"Hey Nova"**.
2. UI tech — desktop UI built in **PySide6 (Qt)** for Phase 1 (Rust/Tauri not installed; keeps core + UI in one Python process). **React Native** for Android.

### Phase 1 implementation notes (2026-10-08)
| Area | Built with |
|---|---|
| Wake word | Vosk small Indian-English model with a wake-phrase grammar (offline, works without training a custom model) |
| Speech-to-text | faster-whisper `small`, local, auto-detects en/hi/mr |
| Text-to-speech | Edge neural voices (en-IN / hi-IN / mr-IN), Windows SAPI fallback offline |
| Brain | Claude Opus 5.5 via Anthropic SDK, manual tool loop, server-side web search/fetch, refusal fallback |
| Agents | System Control, File, Web, Media, Q&A (Claude), plus undo / activity tools — 29 tools |
| Safety | Kill switch, safe/ask/blocked permissions, confirm by click or voice, SQLite action log with undo |
| Reliability | Supervisor restarts on crash, single instance, start with Windows |
| Sync backend | FastAPI + SQLite: accounts (bcrypt/JWT), devices, WebSocket relay with offline queue, LWW doc sync |
| Deferred to Phase 2 | Voice ID (moved with Google/Microsoft agents) |

### Phase 2 implementation notes (2026-10-09)
| Area | Built with |
|---|---|
| AI provider | Pluggable: Claude (default, web search) or Gemini (`gemini-flash-latest`, google-genai SDK; no web search yet) |
| Reminders | Reminders, alarms, timers, repeats (hourly/daily/weekdays/weekly/monthly), undo |
| Memory | Facts, preferences, contacts; injected at the start of each conversation |
| Clipboard | History of 300 items, recall/paste by voice; secrets (keys, tokens, password-like strings) never stored |
| Proactive alerts | Due reminders, meetings soon, important mail, low battery, morning briefing, quiet hours |
| Google agent | Gmail search/read/send/reply/mark-read, Calendar list/create (Meet)/delete, Drive search/open, Contacts |
| Microsoft agent | Outlook mail search/read/send/reply, calendar list/create (Teams)/delete, OneDrive search/open, To Do |
| Account security | OAuth only; tokens encrypted with Windows DPAPI; unlinked accounts' tools are hidden from the model |
| Phone app | Expo (React Native, SDK 57): sign-in, PC picker, chat, voice clips transcribed on the PC, spoken replies, Allow/Deny prompts |
| Sync | Sync server runs inside the desktop app on the LAN; PC client relays phone commands; offline queue |
| Not in this phase | Voice ID (user deferred), Teams chat messages (work accounts only, later), Gemini web search (quota) |

### Phase 3 implementation notes (2026-10-09)
| Area | Built with |
|---|---|
| Screen Vision | `look_at_screen` screenshot tool (Claude + Gemini) |
| Computer-Use | Claude `computer_toolset_20260801` (all 17 members) via pyautogui; screenshots scaled to ≤1366 px with coordinate rescaling; one permission prompt per task; corner fail-safe + kill switch; batch halts on first failure; every action logged |
| Messaging | WhatsApp via WhatsApp Desktop deep link + Enter; Telegram as the user via Telethon (DPAPI-encrypted session) |
| Smart Home | Alexa / Google Home voice relay (no public device API); PC volume raised and restored |
| Meeting notes | WASAPI loopback + mic (soundcard), 30 s Whisper chunks to Markdown, model-written summary & action items |
| MCP plug-ins | MCP Python SDK 2.x client; stdio (command line) and streamable-HTTP servers; tools registered as `mcp_<server>_<tool>`, default "ask" |
| Phone Link (PC) | Request/response actions over the relay; notifications stored + shown as toasts; file transfer via server `/files` (100 MB, 24 h) |
| Phone app | Local Expo module `nova-phone` (Kotlin): NotificationListenerService, foreground keep-alive service, SMS send/read, TelecomManager calls, alarm-stream ringing, battery; file send/receive; EAS build profile for an APK |
| Not verified yet | Kotlin module compile (needs an EAS or local Android build) |

### Phase 4 implementation notes (2026-10-09)
| Area | Built with |
|---|---|
| Automations | 14 trigger types (schedule, interval, app open/close, audio device, USB, Wi-Fi, battery, charger, email, phone notification, start-up); edge-detected polling; instructions run by the assistant when idle; Automations tab |
| Offline mode | Ollama provider (`qwen2.5:3b`), automatic fallback on connection errors, offline-safe tool subset, optional "Local only" mode |
| Live interpreter | Continuous wake-word-free listening, Whisper restricted to the language pair, LLM translation (cloud or local), TTS in the target language, mic muted while speaking, always-on-top panel |
| Play Store setup | `app.config.js` flavors (Play build blocks SMS/call permissions), EAS production AAB profile with auto version codes, store listing (EN/HI), privacy policy, Data safety answers, release checklist, generated icons & feature graphic |
| Not in this phase | Backup/restore, Windows installer, cross-device sync, call subtitles (user choice) |

---

## 9. Competitive Edge — Advanced Features

> **Approved:** CE-1, 2, 4, 5, 6, 7, 9, 10, 11, 12, 14, 15, 16 · **Not included (later):** CE-3, CE-8, CE-13

What makes NOVA better than Alexa, Siri, Google Assistant/Gemini and Microsoft Copilot.

### 9.1 Where competitors fall short
| Competitor | Weakness NOVA targets |
|---|---|
| Alexa | Smart-speaker focused; weak on PC, email, documents; no screen understanding |
| Siri | Apple-only; limited multi-step tasks; weak Indian-language support |
| Google Assistant / Gemini | Google-ecosystem only; can't control desktop apps |
| Microsoft Copilot | Windows/M365-centric; limited voice-first use; no phone ↔ PC agent |
| **NOVA** | **Cross-ecosystem (Google + Microsoft + MCP), voice-first, controls any app, Indian languages, works PC + phone** |

### 9.2 Proposed advanced features
| ID | Feature | What it does |
|---|---|---|
| CE-1 | **Natural real-time voice (barge-in)** | Talk like a human: interrupt Nova mid-sentence, it stops and listens; streaming replies start in < 1 s |
| CE-2 | **Live task board** | Shows Nova's plan and each step in real time; multiple agents work **in parallel** |
| CE-3 | **Background long-running tasks** | "Research the best laptop under ₹70k and tell me by evening" — runs in background, notifies when done |
| CE-4 | **Teach by demonstration** | "Nova, watch me" — records a task once, then repeats it on command (with variations) |
| CE-5 | **Self-learning suggestions** | Notices patterns: "You open these 3 apps every morning — make it a routine?" Learns from corrections |
| CE-6 | **Device handoff ("follows you")** | Start a conversation on phone, continue on PC; the nearest device answers |
| CE-7 | **Personality & custom voice** | Choose Nova's persona (formal, friendly, funny) and voice; optional voice from your own recordings (owner's voice only, with consent) |
| CE-8 | **Emotion-aware replies** | Detects stress/urgency in tone and adjusts (shorter, calmer answers) |
| CE-9 | **Smart routing & cost dashboard** | Easy tasks run on local model (free, fast), hard tasks on Claude; shows monthly API cost and lets you cap it |
| CE-10 | **Daily journal / "What did I do today?"** | Auto summary of your day: meetings, emails, files worked on, time spent per app |
| CE-11 | **Family profiles** | Multiple users recognised by voice, each with own accounts, memory and permissions; kids mode |
| CE-12 | **Skill marketplace** | Share/install community-made routines, automations and agents |
| CE-13 | **Wearables & car** | Smartwatch (Wear OS) and Android Auto support; Bluetooth earbuds as always-on mic |
| CE-14 | **Developer API / SDK** | Other apps and scripts can send commands to Nova or register new agents |
| CE-15 | **Web dashboard** | View history, action log, automations, costs from any browser |
| CE-16 | **Personal knowledge graph** | Memory stored as connected facts (people ↔ projects ↔ dates) for smarter answers |
