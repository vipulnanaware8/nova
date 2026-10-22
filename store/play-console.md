# Play Console answers — Nova (Play Store version)

The Play build (`eas build -p android --profile production`, flavor `play`) has **no SMS, call or Gmail access**
(Gmail is a restricted Google scope that needs a paid CASA security review). It is a standalone AI assistant:
Gemini through Firebase AI Logic, Firebase Authentication, App Check (Play Integrity).
Review every answer yourself before submitting — you are responsible for their accuracy. Updated 2026-10-17.

## Store listing URLs
| Field | Value |
|---|---|
| Privacy policy | https://nova-assistant-1014430.web.app/privacy.html |
| Account deletion URL | https://nova-assistant-1014430.web.app/delete-account.html |
| Support email | vipulnanaware8@gmail.com |

## App content → Data safety

**Does your app collect or share any of the required user data types?** Yes.
**Is all user data encrypted in transit?** Yes (HTTPS to Google/Firebase and the live-info services).
**Can users request deletion?** Yes — in the app (Settings → Delete my account and data) and on the web
(delete-account.html).

Data sent to Google (Firebase, Gemini) counts as *collected*; Google acts as a service provider, so it is **not
"shared"**. Live-info requests (weather/news/search) send only the question text, no user identifiers.

| Data type | Collected | Shared | Optional? | Purpose | Ephemeral? |
|---|---|---|---|---|---|
| Personal info → Name | Yes | No | Optional (account) | Account management | No |
| Personal info → Email address | Yes | No | Optional (account) | Account management | No |
| Personal info → Phone number | Yes | No | Optional (phone login) | Account management | No |
| Messages → Other in-app messages (questions/replies) | Yes | No | Required | App functionality | Yes (processed by Gemini; history stays on the phone) |
| Audio → Voice or sound recordings | Yes | No | Optional | App functionality | Yes |
| Photos and videos → Photos | Yes | No | Optional | App functionality | Yes |
| Files and docs | Yes | No | Optional | App functionality | Yes |
| Calendar → Calendar events | Yes | No | Optional | App functionality | Yes |
| Contacts | No (read on the device only, never sent) | — | — | — | — |
| App info and performance | No | — | — | — | — |
| Device or other IDs | No (App Check token carries no user ID) | — | — | — | — |

## App content → other declarations

| Section | Answer |
|---|---|
| Ads | No ads |
| App access | All features work without special access. Login is optional ("Continue without an account"). Give reviewers a test email + password anyway (create one in the app; don't reuse a real password). |
| Content rating | Questionnaire → category "Utility/Productivity"; the app shows **AI-generated content** and lets users ask open questions → answer the user-generated/AI content questions honestly |
| AI-generated content | Users can report any answer (⚑ Report under each reply → email to support). The model is Google Gemini with Google's safety filters. |
| Target audience | 18+ (not designed for children) |
| News app | No |
| Government / Financial / Health | No |

## Foreground service declaration (Android 14+)

Type: **microphone** (`FOREGROUND_SERVICE_MICROPHONE`).
Description: "Optional 'Hey Nova' hands-free listening. When the user turns on 'Always listening' in Settings, a
foreground service listens for the wake word on the device (on-device keyword spotting, nothing is sent until the
wake word is heard) and shows a persistent notification. The user can turn it off from the notification or Settings."
Play asks for a short **video**: open Settings, turn on Always listening, show the notification, say "Hey Nova",
show Nova answering, then turn it off.

## Permissions to explain
| Permission | Why |
|---|---|
| RECORD_AUDIO | Voice questions and the optional wake word |
| CAMERA / photos | Ask about a photo the user takes or picks |
| READ_CONTACTS | Find the contact the user asks Nova to message (WhatsApp) |
| POST_NOTIFICATIONS | Reminders and the listening notification |
| SYSTEM_ALERT_WINDOW | Optional floating Nova bubble over other apps after "Hey Nova" (explained before asking) |
| Removed in the Play build | SEND_SMS, READ_SMS, CALL_PHONE, REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, USE_FULL_SCREEN_INTENT |

## After the first upload (App Check)
1. Play Console → **Setup → App signing** → copy the **App signing key SHA-256** (and SHA-1).
2. Firebase console → Project settings → Android app → **Add fingerprint** (both) — otherwise Google login fails in the
   Play build.
3. Firebase console → **App Check → Apps → Android → Play Integrity** → register with that SHA-256.
4. Watch App Check → **APIs → Firebase AI Logic** metrics for a few days; when nearly all requests are verified,
   click **Enforce**. (Sideloaded test APKs then need a debug token: their token is printed in logcat as
   "DebugAppCheckProvider".) The website also calls AI Logic, so set up reCAPTCHA for it first or it stops working.
