# NOVA — Setup & Usage (Phases 1–4)

## 1. Install (one time)

```powershell
cd "D:\AI VOICE ASSISTANT"
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## 2. Start Nova

Double-click **`Open Nova.bat`**. Nova appears as a glowing orb icon in the system tray.

On first launch:
1. The Settings tab opens. Choose the **AI model** and paste its key, then click **Save key**.
   Keys are stored in Windows Credential Manager, not in a file.
   - **Claude (recommended):** key from console.anthropic.com (`sk-ant-...`). Includes live web search.
   - **Gemini:** key from aistudio.google.com. Works with all of Nova's tools; no web search (yet).
2. Nova downloads its offline speech models once (~36 MB wake-word model, ~480 MB speech model).
3. Nova registers itself to **start with Windows** (turn off in Settings).

Closing the window does **not** stop Nova — it keeps listening in the tray. Use tray → *Quit Nova* to exit.

## 3. Talking to Nova

| How | What to do |
|---|---|
| Wake word | Say **"Hey Nova"**, wait until the orb shows it is listening (there is no sound), speak. Or say it in one breath: "Hey Nova, open Chrome". |
| Push-to-talk | **Win + Alt + Space**, then speak |
| Type | **Win + Alt + N** opens the command bar anywhere (**Ctrl + Alt + N** if OneNote already uses it) |
| Phone | The Nova phone app (section 8) |
| Kill switch | Say **"Nova stop"**, press **Ctrl + Alt + X**, click the orb, or the Stop button |
| Undo | Say/type "undo", or Activity tab → *Undo last action* |

Languages: English, Hindi, Marathi, Hinglish — Nova answers in the language you use.

Try:
- "Open VS Code" · "Close Notepad" · "Set volume to 30" · "Dark mode on" · "Lock my PC"
- "Find PDFs I downloaded this week" · "Move the latest PDF to Documents" · "Undo"
- "Play Arijit Singh on YouTube" · "Next song" · "What's the weather in Pune?"
- "Remind me to call Dad at 7 pm" · "Set a 10 minute timer for tea" · "Wake me up at 6:30 every weekday"
- "Remember that my boss is Priya, priya@company.com" · "What do you know about my boss?"
- "Paste what I copied 10 minutes ago" · "Show my clipboard history"
- "Read my unread emails" · "Reply to Rahul saying I'll join at 5" · "What's on my calendar tomorrow?"
- "Schedule a Teams meeting with Priya on Friday at 3" · "Add 'buy milk' to my To Do"
- "यूट्यूब पर गाने चलाओ" · "आवाज कमी कर" · "kal subah 7 baje yaad dilana"

## 4. Proactive alerts

Nova speaks up on its own (Settings to change or turn off):
- reminders, alarms and timers you set (always spoken)
- meetings starting soon (Google and Outlook calendars; default 10 minutes before)
- new **important** email (Gmail "Important", Outlook "High importance")
- battery low (default 15%, when unplugged)
- a **morning briefing** at 08:30 (calendar, important mail, reminders)

During **quiet hours** (default 23:00–07:00) alerts only show as notifications.

## 5. Link Google (Gmail, Calendar, Drive, Contacts)

One-time setup (~5 minutes, free):
1. Open https://console.cloud.google.com → create a project (e.g. "Nova").
2. **APIs & Services → Library**: enable **Gmail API**, **Google Calendar API**, **Google Drive API**, **People API**.
3. **APIs & Services → OAuth consent screen** (Google Auth Platform): choose **External**, fill the app name
   and your email. Under **Audience → Test users**, add your own Gmail address.
4. **Clients → Create client** → type **Desktop app** → **Download JSON**.
5. In Nova: **Accounts → Google → Import OAuth client file...** → pick that JSON → **Connect Google**.
   Your browser opens; sign in and allow access. (Google shows "unverified app" because it's your own
   private app — click *Continue*.)

## 6. Link Microsoft (Outlook, Calendar, Teams meetings, OneDrive, To Do)

One-time setup (~5 minutes, free):
1. Open https://portal.azure.com → **Microsoft Entra ID → App registrations → New registration**.
2. Name "Nova". Supported account types: **Accounts in any organizational directory and personal
   Microsoft accounts**.
3. Redirect URI: platform **Public client/native (mobile & desktop)**, URI `http://localhost` → **Register**.
4. Copy the **Application (client) ID**.
5. In Nova: **Accounts → Microsoft** → paste the client ID → **Connect Microsoft** → sign in and accept.

Teams meeting links work with work/school accounts; personal accounts get normal calendar events.

## 7. Permissions & safety

Settings → Permissions lets you set every action to **safe** (runs immediately), **ask** (confirm first,
by click, by saying yes/no, or on your phone) or **blocked** (never). Sending email, creating or
deleting calendar events, deleting files, closing apps, sleep and shutdown ask by default.
Every action is recorded in the **Activity** tab.

Tokens for Google/Microsoft are stored encrypted with Windows DPAPI (`%APPDATA%\Nova\secure`), readable
only by your Windows account. Disconnecting revokes Nova's access. Clipboard history never stores text that
looks like a password, API key or token.

## 8. Phone app (Android)

The PC runs the sync server itself (Accounts → *Run the sync server on this PC*), so the phone connects over
your Wi-Fi with no cloud setup.

**On the PC** (Accounts → Phone link): enter an email + password → **Create account** (first time) or
**Sign in**. Note the **Phone app address** shown (e.g. `http://192.168.1.20:8765`).
If Windows Firewall asks, allow Python on **Private networks**.

**On the phone:**
1. Install **Expo Go** from the Play Store.
2. On the PC:
   ```powershell
   cd "D:\AI VOICE ASSISTANT\mobile"
   npx expo start
   ```
3. Scan the QR code with Expo Go (phone and PC on the same Wi-Fi).
4. In Nova on the phone: enter the Phone app address, the same email/password → **Sign in**.

Then type or tap the mic: your words are sent to the PC, transcribed there (all 4 languages),
run by Nova, and the answer is shown and spoken on the phone. Risky actions pop up an Allow/Deny
prompt on the phone. If the PC is off, commands wait and run when it's back.

## 9. Phase 3 features

### Screen Vision & Computer-Use
- "What's on my screen?", "Explain this error", "Read this page to me" — works with Claude and Gemini.
- "Fill in this form with my details", "In Paint, draw a circle", "Rename these files in Explorer" —
  Nova moves the mouse and types for you (**Claude only**).
- Nova asks once per task before taking control (Settings → Permissions → `computer_control` to change).
- To take back control instantly: move the mouse into the **top-left corner**, say **"Nova stop"**,
  or press **Ctrl + Alt + X**. The orb turns orange while Nova is in control.
- Nova never types passwords, card numbers or OTPs — it asks you to.

### Messaging
- **WhatsApp:** install **WhatsApp Desktop** (Microsoft Store) and sign in. Then: "WhatsApp Dad that I'll be
  late" (uses the number Nova remembers, or your Google contacts). To read: "Open my WhatsApp chat with Dad
  and read the last messages".
- **Telegram:** get an **API ID** and **API hash** at https://my.telegram.org → *API development tools*
  (free). In Nova: Accounts → Telegram → enter them + your phone → **Send code** → enter the code
  Telegram sends you (and your 2-step password if you have one) → **Connect**.
  Then: "Any unread Telegram messages?", "Telegram Rahul: meeting moved to 5".

### Smart home (Alexa / Google Home)
Settings → *Smart home speaker* → Alexa or Google Home. Keep the speaker within earshot of the PC.
"Turn off the bedroom light" → Nova says "Alexa, turn off the bedroom light" out loud (raising PC volume
for a moment if needed). Alexa and Google don't offer a public API for PCs, so Nova can't confirm
whether the device responded.

### Meeting notes
"Start meeting notes for the weekly sync" → Nova transcribes whatever your PC plays (Teams, Meet, Zoom)
plus your microphone, every 30 seconds, into `Documents\Nova Meetings`. "Stop meeting notes" → Nova
writes a summary with decisions and action items at the top of the file and opens it.
Always tell the other participants that the meeting is being transcribed.

### MCP plug-ins
Plugins tab → **Add plug-in** → name + command line or URL → **Save & restart plug-ins**. Examples:

| Plug-in | Command |
|---|---|
| Files in a folder | `npx -y @modelcontextprotocol/server-filesystem C:\Users\you\Documents` |
| GitHub | `npx -y @modelcontextprotocol/server-github` with env `GITHUB_PERSONAL_ACCESS_TOKEN=...` |
| Any remote MCP server | `https://example.com/mcp` |

Plug-in actions ask before running; allow specific ones in Settings → Permissions.

### Phone app build (notifications, SMS, calls, find my phone)
These need the full Nova app instead of Expo Go. Build an installable APK with Expo's free cloud build:

```powershell
cd "D:\AI VOICE ASSISTANT\mobile"
npm install -g eas-cli
eas login                      # free Expo account
eas build -p android --profile preview
```

When it finishes, open the link on your phone, download and install the APK (allow "Install unknown apps").
Then in the app tap **📱 Phone link**:
- **Stay connected in the background** — keeps the link to your PC open (shows a quiet notification)
- **Show this phone's notifications on the PC** — turn on "Nova phone link" in the screen that opens
- **Allow SMS & calls from the PC**
- **Send a file to the PC** — arrives in `Downloads\Nova from Phone`

From the PC: "Find my phone", "Read my latest SMS", "Text Mom I'm on my way", "Call Dad",
"Send the latest PDF to my phone", "What's my phone's battery?", "Any WhatsApp notifications on my phone?"

## 10. Phase 4 features

### Automations
Just ask Nova:
- "When I connect my headphones, open Spotify"
- "Every weekday at 9:30, open Outlook and Teams"
- "Every Friday at 6 pm, zip my Projects folder to Documents\Backups"
- "When I connect to my home Wi-Fi, turn on the living room light"
- "When my battery drops below 20%, turn on dark mode and lower brightness to 40"
- "When an email from my boss arrives, read it to me"
- "When I get a WhatsApp notification containing 'urgent', tell me out loud"

Triggers: time/days, every N minutes, an app opens or closes, an audio device (headphones/speaker) connects,
a USB drive is plugged in, Wi-Fi connects/disconnects, battery below N%, charger plugged/unplugged, email
from someone (Gmail/Outlook), a phone notification, Nova starting.

The **Automations** tab lists them with an on/off switch, **Run now** and **Delete**. Automations wait until
Nova is free, so they never interrupt you; risky actions still ask for confirmation. Scheduled automations run
only while the PC is on (a missed time is skipped).

### Offline mode
When the internet is down, Nova automatically answers with a local model (`qwen2.5:3b` via **Ollama**) and
says so on screen. Offline it can control the PC, files, media, volume/brightness, reminders, timers, memory,
clipboard and automations — not email, calendar, web search or computer-use. Setup (once, ~1.9 GB):

```powershell
ollama pull qwen2.5:3b
```

Settings → *AI model* → **Local only** makes Nova fully private (never uses the cloud), with fewer abilities.
The model loads only when needed and unloads after 5 minutes to save memory.

### Live interpreter (face to face)
"Start the interpreter between English and Hindi" (or Marathi). A panel appears at the top of the screen.
Each person speaks one sentence at a time — no wake word needed. Nova detects which of the two languages was
spoken, shows the original and the translation in large text, and speaks the translation in the other
language. Say **"stop interpreter"** or click **Stop** to finish. Works offline too (with the local model,
lower quality).

### Google Play release
Everything for publishing the phone app is in the `store` folder:
- `release-checklist.md` — step-by-step from developer account to production rollout
- `listing.md` — store title, descriptions (English + Hindi)
- `privacy-policy.html` — fill in the date and support email, then host it at a public URL
- `play-console.md` — answers for Data safety, permissions, foreground-service declaration
- `graphics/` — 512 px icon and 1024×500 feature graphic (regenerate with `tools/make_icons.py`)

Two phone builds:

| Build | Command | Has SMS & calls | For |
|---|---|---|---|
| Full APK | `eas build -p android --profile preview` | Yes | Installing yourself |
| Play Store | `eas build -p android --profile production` | No (Play policy) | Google Play |

## 10b. New: Voice ID, journal, suggestions, task board, teaching, barge-in, dashboard

### Voice ID (only you get full access)
Settings → **Set up my voice** (or tray → *Set up Voice ID*) → read 4 sentences aloud. Afterwards, voices
Nova doesn't recognise are in **guest mode**: they can ask the time, play/pause music, change volume, set timers
and ask general questions — but not email, files, messages, calendar, memories or PC control.
Guest commands show "(guest voice)" in the chat. Voice ID runs on your PC (no audio leaves it) and adds no delay.
If Nova mistakes you for a guest, run setup again in a quiet room. "Forget my voice" removes it.

### Interrupting Nova (barge-in)
Settings → *Interrupting Nova*:
- **Automatic** (default): with headphones, just start talking; with speakers, say **"Nova"**.
- **Any speech**: talking always interrupts (best with headphones — on speakers Nova may hear herself).
- **Only "Nova"**.

### Daily journal
Nova notes which app is in front (and its window title) while you're at the PC — never private/incognito
windows or password managers. Data stays on this PC for 30 days. Ask **"What did I do today?"** or
**"What did I do yesterday?"**, and at **21:00** Nova gives a short spoken summary (change the time or
turn it off in Settings).

### Self-learning suggestions
When Nova notices a routine — e.g. you open Chrome, VS Code and Spotify around 9:00 on most weekdays — a card
appears: **Yes, automate it** creates the automation; **No thanks** means it's never suggested again.
At most one suggestion a day, never during quiet hours.

### Live task board
For requests with several steps, a small panel next to the orb shows each step live (● working, ✓ done,
✗ failed) and fades out when Nova finishes. Turn off in Settings.

### Teach by demonstration
Say **"Nova, watch me — call it attendance form"**, do the task with mouse and keyboard, then press
**Ctrl + Alt + R**. Later: **"Nova, do attendance form"** (Nova asks before taking the mouse; move the mouse
to the top-left corner to stop). "What have I taught you?" lists tasks; "Forget attendance form" deletes one.
Replays are exact, so keep windows in the same place as when you recorded. Don't type passwords while
Nova is watching.

### Web dashboard
Requires the PC to be signed in under Accounts → Phone link. Open **tray → Open web dashboard**, or on your
phone (same Wi-Fi) go to `http://<PC address>:8765/dashboard` (shown in Accounts). Sign in with the same
Nova account. You'll see today's time per app, what you worked on, what Nova did, automations (on/off),
reminders and memories, plus an **Ask Nova** box.

## 10c. Telegram bot, past chats, learned skills, scheduled jobs

### Telegram bot (chat with Nova from anywhere)
1. In Telegram open **@BotFather**, send `/newbot`, pick a name → it gives you a token like `123456789:AA…`.
2. Nova › **Accounts › Telegram bot** → paste the token → **Connect**. The status line shows a 6-digit code.
3. Send that code to your new bot in Telegram. From then on the bot answers **only your chat**
   (anyone else gets "This Nova is private"). Disconnect forgets the token and the pairing.
- Text, voice notes (transcribed on the PC), photos and files work; risky actions ask with ✅ Allow / ❌ Deny buttons.
  `/stop` stops the current task. The PC must be on with Nova running.

### WhatsApp (chat with Nova like a contact, official Meta API)
1. developers.facebook.com → log in → **My Apps → Create app** → use case "Other" → type **Business** → name it Nova.
2. In the app: **Add product → WhatsApp → Set up**. Meta gives you a free **test number**.
3. **WhatsApp → API Setup**: copy the **Phone number ID**. Under "To", add **your own WhatsApp number** and enter the
   code WhatsApp sends you.
4. **App settings → Basic**: copy the **App ID** and **App secret** (Show).
5. Permanent token: business.facebook.com → Settings → **Users → System users** → Add (Admin) → **Add assets** → your
   app (full control) → **Generate token** → pick the app, permissions `whatsapp_business_messaging` and
   `whatsapp_business_management`, expiry "Never" → copy. (The API Setup page's temporary token works for 24 h.)
6. Nova › **Accounts › WhatsApp** → paste Phone number ID, App ID, your number, token, app secret → **Connect**.
   Nova opens the secure tunnel and registers the webhook by itself. Then save the test number as a contact
   ("Nova") and message it.
- Nova replies only to your number. Scheduled jobs can be sent to WhatsApp within 24 h of your last message to Nova.

### Scheduled jobs delivered to Telegram
Say or type e.g. "every morning at 8 send me my calendar and the weather on Telegram" or
"tomorrow at 7:30 send me a news summary". One-time jobs switch themselves off after running.

### Past chats + memory
Every conversation is saved on this PC (365 days) and searchable: "what did I ask about the bank last week?".
Nova also saves lasting facts by itself. "Delete my chat history" clears it (asks first).
Settings in `settings.json`: `chat_history`, `auto_memory`.

### Learned skills
After any task that takes several steps, Nova saves the steps that worked and reuses them next time a similar
request comes ("what skills have you learned?", "forget learned skill 3"). Setting: `learned_skills`.

## 11. Tuning

| Setting | Effect |
|---|---|
| AI model | Claude (best tools, web search), Gemini, or Local only (offline). |
| Effort (low → xhigh) | Claude only. Higher = smarter on hard tasks, slower and costlier. |
| Speech model (tiny → medium) | Bigger = better Hindi/Marathi accuracy but slower. `small` is the default. |

Settings file: `%APPDATA%\Nova\settings.json` · Log: `%APPDATA%\Nova\nova.log`

## 12. Standalone sync server (optional)

To host sync somewhere other than this PC:

```powershell
cd server
..\.venv\Scripts\python -m pip install -r requirements.txt
$env:NOVA_SYNC_SECRET = "<a long random string>"
..\.venv\Scripts\python -m uvicorn nova_sync.main:app --host 0.0.0.0 --port 8765
```

API docs at http://localhost:8765/docs. Put it behind HTTPS before exposing it to the internet.

## 13. Tests

```powershell
.venv\Scripts\python -m pytest tests                  # desktop (79 tests)
cd server; ..\.venv\Scripts\python -m pytest tests     # sync server (6 tests)
cd mobile; npx tsc --noEmit; npx expo lint             # phone app
```

## Login like ChatGPT (Firebase) — Google, Microsoft, phone, email

One free Firebase project powers the login on the PC, the web page and the phone.

1. Go to **console.firebase.google.com** → **Create a project** → name it `Nova` (you can turn Google Analytics off).
2. **Build → Authentication → Get started → Sign-in method** and enable:
   - **Google**: pick your support email → Save.
   - **Email/Password** → Save.
   - **Phone** → Save. Real SMS may need the Blaze (pay-as-you-go) plan. You can add test numbers for free.
   - **Microsoft** (optional): needs an app in portal.azure.com → App registrations. Paste its Application ID and a client
     secret, and add the redirect URI that Firebase shows into the Azure app.
3. **Project settings (⚙) → Your apps → Web (`</>`)**: register "Nova web", then copy the whole
   `const firebaseConfig = { … }` block. Paste it into Nova on the PC at the login screen
   (**Set up login (paste Firebase config)…**). To show the login screen again later: tray → **Sign out**.
4. **Your apps → Android**: package `com.nova.assistant`, then add the SHA-1
   `90:78:D9:85:2D:BF:5B:A7:57:E1:DE:56:B2:F1:08:36:20:86:1A:33` and (for phone OTP) the SHA-256
   `55:BE:F5:D7:7D:B2:3F:C2:E9:F2:2E:54:62:98:6A:4D:33:19:AF:5F:2B:EF:6D:25:CA:C6:D1:08:8C:EF:2C:2A`.
   Download **google-services.json** and put it in `D:\AI VOICE ASSISTANT\mobile\`, then rebuild the phone app.
5. The web page logs in at `http://localhost:8765/login` on the PC. On other devices, use the code from
   Accounts → Phone link → **Web sign-in code** (Google only allows its login popup on localhost or https).
