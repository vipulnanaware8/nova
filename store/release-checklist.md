# Play Store release checklist — Nova

## One-time setup
- [ ] Google Play developer account (US $25 one-time) at https://play.google.com/console — needs identity verification
- [x] Package name: **com.nova.assistant** (no published app uses it; permanent after the first upload)
- [ ] Free Expo account; `npm install -g eas-cli`; `eas login`
- [x] Privacy policy online: https://nova-assistant-1014430.web.app/privacy.html
- [x] Account deletion page: https://nova-assistant-1014430.web.app/delete-account.html
- [x] In-app: ⚑ Report under every answer, Settings → Delete my account and data, Privacy policy link
- [x] Play build has no SMS / calls / Gmail; App Check (Play Integrity) tokens sent - enforce after the first upload

## Build
```powershell
cd "D:\AI VOICE ASSISTANT\mobile"
eas build -p android --profile production     # Play version: .aab, no SMS/call permissions
```
EAS creates and stores the upload signing key for you on the first build (keep "Let EAS manage" selected).
Play App Signing then holds the final app signing key.

## Play Console
- [ ] Create app → name "Nova – PC Voice Assistant", app, free
- [ ] Store listing: text from `store/listing.md`, icon + feature graphic from `store/graphics/`, 2–8 phone screenshots
- [ ] App content: answers from `store/play-console.md` (privacy policy, data safety, ads, content rating,
      target audience, foreground service declaration + video, app access)
- [ ] Testing → Internal testing → create release → upload the `.aab` → add yourself as a tester
- [ ] New personal developer accounts must run a **closed test with at least 12 testers for 14 days** before
      production access — plan for this
- [ ] Production → create release → roll out

## Optional: automatic uploads
Create a Google Cloud service account with Play Console access, save its JSON key as
`mobile/play-service-account.json` (git-ignored), then: `eas submit -p android --profile production`.

## Every update
- [ ] `eas build -p android --profile production` (the version code increments automatically)
- [ ] Upload to the same track, write release notes, roll out
