# Play Console answers — Nova (Play Store version)

The Play build (`eas build -p android --profile production`) has **no SMS or call permissions**.
Answers below are for that build. Review them yourself before submitting — you are responsible for their accuracy.

## App content → Data safety

**Does your app collect or share any of the required user data types?** Yes.
("Collected" means sent off the device. The data goes to the sync server the user runs — normally their own PC —
but Google counts any transmission off the device, so declare it.)

**Is all of the user data collected by your app encrypted in transit?** **No** — on the user's own Wi-Fi the
connection is HTTP. (If you later require HTTPS sync servers, change this to Yes.)

**Do you provide a way for users to request that their data is deleted?** Yes — sign out removes the device;
the privacy policy explains deleting the sync database.

| Data type | Collected | Shared | Optional? | Purpose |
|---|---|---|---|---|
| Personal info → Email address | Yes | No | Required (account) | Account management |
| Audio → Voice or sound recordings | Yes | No | Optional | App functionality |
| Messages → Other in-app messages (commands/replies) | Yes | No | Required | App functionality |
| App info and performance | No | — | — | — |
| Files and docs | Yes | No | Optional | App functionality |
| Device or other IDs | No | — | — | — |
| Notifications content (declare under "Messages → Other in-app messages" or "App activity → Other user-generated content") | Yes | No | Optional | App functionality |

Processed ephemerally: voice recordings (transcribed on the user's PC and discarded).

## App content → other declarations

| Section | Answer |
|---|---|
| Privacy policy | Public URL of `store/privacy-policy.html` (e.g. GitHub Pages) |
| Ads | No ads |
| App access | "All functionality requires the Nova desktop app on a Windows PC. Reviewers: sign in with a test account on a test sync server" — provide a reachable test server URL + login, or explain that a PC is required |
| Content rating | Questionnaire → Utility/Productivity, no objectionable content |
| Target audience | 18+ (or 13+), not designed for children |
| News app | No |
| Government app | No |
| Financial features | None |
| Health | No |

## Foreground service declaration (required on Android 14+)

Type: **Special use** (`FOREGROUND_SERVICE_SPECIAL_USE`).
Description: "Keeps a connection to the user's own PC open so the user can control their PC from the phone and
receive requests from it (e.g. 'find my phone'). Only runs when the user turns on 'Stay connected in the
background', and shows a persistent notification."
Play asks for a short **video** showing the feature: record turning the switch on and the notification appearing.

## Notification listener

No separate form, but Play reviews it under the **Permissions and APIs that access sensitive information**
policy. The feature is user-initiated, off by default, and explained in the app and privacy policy.

## Sensitive permissions not in the Play build

`SEND_SMS`, `READ_SMS`, `CALL_PHONE` are removed via `android.blockedPermissions` (see `mobile/app.config.js`).
Play only allows SMS/Call Log access for default SMS/dialer apps, so these features stay in the sideloaded
full APK (`--profile preview`).
