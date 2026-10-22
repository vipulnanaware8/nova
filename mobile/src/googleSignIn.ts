// "Continue with Google": the native Android account picker, returning a Google ID token that the
// PC's Nova Sync server checks. The library's native part only exists in the installed Nova app,
// so it is loaded lazily (importing it in Expo Go would crash the app).
import { TurboModuleRegistry } from 'react-native';
import { isPlayBuild } from './support';

type Lib = typeof import('@react-native-google-signin/google-signin');

export const googleSignInAvailable = TurboModuleRegistry.get('RNGoogleSignin') != null;

function lib(): Lib | null {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  return googleSignInAvailable ? (require('@react-native-google-signin/google-signin') as Lib) : null;
}

/** Shows the account picker. Returns the ID token, or null if the user backed out. */
export async function googleIdToken(webClientId: string): Promise<string | null> {
  const g = lib();
  if (!g) throw new Error('Google sign-in needs the installed Nova app (it is not available in Expo Go).');
  const { GoogleSignin, isErrorWithCode, statusCodes } = g;
  GoogleSignin.configure({ webClientId });
  try {
    await GoogleSignin.hasPlayServices({ showPlayServicesUpdateDialog: true });
    try {
      await GoogleSignin.signOut();  // always let the owner pick the account
    } catch {
      // nobody signed in yet
    }
    const res = await GoogleSignin.signIn();
    if (res.type !== 'success') return null;
    if (!res.data.idToken) throw new Error('Google did not return a sign-in token.');
    return res.data.idToken;
  } catch (e) {
    if (isErrorWithCode(e)) {
      if (e.code === statusCodes.SIGN_IN_CANCELLED) return null;
      if (e.code === statusCodes.PLAY_SERVICES_NOT_AVAILABLE) throw new Error('Google Play services is missing or out of date.');
      if (String(e.code) === '10' || /DEVELOPER_ERROR/i.test(e.message)) {
        throw new Error('Google sign-in isn\'t set up for this app yet: the Android OAuth client in Google Cloud ' +
          'needs package com.nova.assistant and this app\'s SHA-1 fingerprint.');
      }
    }
    throw e instanceof Error ? e : new Error(String(e));
  }
}

// ------------------------------------------------------------ Nova on the phone (no PC)

// The Play build asks for Calendar only: Gmail is a "restricted" scope that needs a paid security review (CASA)
export const GOOGLE_SCOPES = isPlayBuild
  ? ['https://www.googleapis.com/auth/calendar']
  : ['https://www.googleapis.com/auth/gmail.modify', 'https://www.googleapis.com/auth/calendar'];

export type GoogleProfile = { email: string; name: string };

/** Account picker + Gmail/Calendar consent. Null if the user backed out. */
export async function googleSignInStandalone(): Promise<GoogleProfile | null> {
  const g = lib();
  if (!g) throw new Error('Google sign-in needs the installed Nova app.');
  const { GoogleSignin, isErrorWithCode, statusCodes } = g;
  GoogleSignin.configure({ scopes: GOOGLE_SCOPES });
  try {
    await GoogleSignin.hasPlayServices({ showPlayServicesUpdateDialog: true });
    const res = await GoogleSignin.signIn();
    if (res.type !== 'success') return null;
    return { email: res.data.user.email, name: res.data.user.name ?? res.data.user.givenName ?? '' };
  } catch (e) {
    if (isErrorWithCode(e)) {
      if (e.code === statusCodes.SIGN_IN_CANCELLED) return null;
      if (String(e.code) === '10' || /DEVELOPER_ERROR/i.test(e.message)) {
        throw new Error('Google sign-in isn\'t set up yet: add an Android OAuth client in Google Cloud for ' +
          'com.nova.assistant with SHA-1 8F:37:18:72:5A:A3:05:FD:1F:43:E1:96:C3:A8:AD:5C:19:64:00:13. ' +
          'Tap "Continue without an account" to use Nova now.');
      }
    }
    throw e instanceof Error ? e : new Error(String(e));
  }
}

export async function googleSignOutStandalone(): Promise<void> {
  try {
    await lib()?.GoogleSignin.signOut();
  } catch {
    // already signed out
  }
}
