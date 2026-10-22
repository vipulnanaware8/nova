// ChatGPT-style login on the phone with Firebase Authentication: Google, Microsoft, phone OTP and
// email + password. React Native Firebase is only in builds made with google-services.json (see
// app.config.js), so it is loaded lazily and `firebaseReady` is false otherwise.
import Constants from 'expo-constants';

import { GOOGLE_SCOPES, type GoogleProfile } from './googleSignIn';

type AuthLib = typeof import('@react-native-firebase/auth');
type GoogleLib = typeof import('@react-native-google-signin/google-signin');

function detectFirebase(): boolean {
  // only builds made with google-services.json have Firebase (Expo Go never does)
  if (!Constants.expoConfig?.extra?.firebase) return false;
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const app = require('@react-native-firebase/app') as typeof import('@react-native-firebase/app');
    app.getApp();  // throws if the native Firebase app isn't there
    return true;
  } catch {
    return false;
  }
}

export const firebaseReady = detectFirebase();

function auth(): AuthLib {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  return require('@react-native-firebase/auth') as AuthLib;
}

function profileOf(user: { email: string | null; phoneNumber: string | null; displayName: string | null }): GoogleProfile {
  const email = user.email ?? `${(user.phoneNumber ?? '').replace('+', '')}@phone.nova`;
  return { email, name: user.displayName ?? user.phoneNumber ?? email.split('@')[0] };
}

export function friendlyError(e: unknown): string {
  const code = (e as { code?: string })?.code ?? '';
  const map: Record<string, string> = {
    'auth/invalid-credential': 'Wrong email or password.',
    'auth/wrong-password': 'Wrong email or password.',
    'auth/user-not-found': 'No account with that email.',
    'auth/email-already-in-use': 'That email already has an account — log in instead.',
    'auth/weak-password': 'Use at least 6 characters.',
    'auth/invalid-phone-number': 'Check the phone number (include +91).',
    'auth/invalid-verification-code': "That code isn't right.",
    'auth/too-many-requests': 'Too many tries — wait a minute.',
    'auth/operation-not-allowed': "This login method isn't switched on in Firebase yet (Authentication → Sign-in method).",
    'auth/account-exists-with-different-credential': 'You already signed up with another method for this email — use that one.',
  };
  return map[code] ?? (e instanceof Error ? e.message : String(e));
}

export async function googleLogin(): Promise<GoogleProfile | null> {
  const a = auth();
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { GoogleSignin, isErrorWithCode, statusCodes } = require('@react-native-google-signin/google-signin') as GoogleLib;
  GoogleSignin.configure({ webClientId: Constants.expoConfig?.extra?.firebaseWebClientId, scopes: GOOGLE_SCOPES });
  try {
    await GoogleSignin.hasPlayServices({ showPlayServicesUpdateDialog: true });
    const res = await GoogleSignin.signIn();
    if (res.type !== 'success' || !res.data.idToken) return null;
    const cred = await a.signInWithCredential(a.getAuth(), a.GoogleAuthProvider.credential(res.data.idToken));
    return profileOf(cred.user);
  } catch (e) {
    if (isErrorWithCode(e) && e.code === statusCodes.SIGN_IN_CANCELLED) return null;
    throw new Error(friendlyError(e));
  }
}

export async function microsoftLogin(): Promise<GoogleProfile> {
  const a = auth();
  const provider = new a.OAuthProvider('microsoft.com');
  provider.setCustomParameters({ prompt: 'select_account' });
  try {
    // RNFirebase types OAuthProvider and AuthProvider separately; it is accepted at runtime
    return profileOf((await a.signInWithPopup(a.getAuth(), provider as unknown as Parameters<AuthLib["signInWithPopup"]>[1])).user);
  } catch (e) {
    throw new Error(friendlyError(e));
  }
}

export type OtpSession = { confirm: (code: string) => Promise<GoogleProfile> };

export async function phoneLogin(number: string): Promise<OtpSession> {
  const a = auth();
  let n = number.replace(/[\s-]/g, '');
  if (/^\d{10}$/.test(n)) n = `+91${n}`;
  try {
    const confirmation = await a.signInWithPhoneNumber(a.getAuth(), n);
    return {
      confirm: async (code: string) => {
        try {
          const cred = await confirmation.confirm(code.trim());
          if (!cred) throw new Error("That code isn't right.");
          return profileOf(cred.user);
        } catch (e) {
          throw new Error(friendlyError(e));
        }
      },
    };
  } catch (e) {
    throw new Error(friendlyError(e));
  }
}

/** Log in; if there's no such account, create it (ChatGPT-style single email flow). */
export async function emailLogin(email: string, password: string, name: string, create: boolean): Promise<GoogleProfile> {
  const a = auth();
  const fa = a.getAuth();
  try {
    if (create) {
      const cred = await a.createUserWithEmailAndPassword(fa, email.trim(), password);
      if (name.trim()) await a.updateProfile(cred.user, { displayName: name.trim() });
      return { email: email.trim().toLowerCase(), name: name.trim() || email.split('@')[0] };
    }
    return profileOf((await a.signInWithEmailAndPassword(fa, email.trim(), password)).user);
  } catch (e) {
    throw Object.assign(new Error(friendlyError(e)), { code: (e as { code?: string })?.code });
  }
}

export async function resetPassword(email: string): Promise<void> {
  const a = auth();
  await a.sendPasswordResetEmail(a.getAuth(), email.trim());
}

/** Delete the Firebase account (Play policy: in-app account deletion). Throws 'auth/requires-recent-login'
 * when the last sign-in is old - the user signs in again and retries. */
export async function deleteFirebaseAccount(): Promise<void> {
  if (!firebaseReady) return;
  const a = auth();
  const user = a.getAuth().currentUser;
  if (user) await a.deleteUser(user);
}

export async function firebaseLogout(): Promise<void> {
  if (!firebaseReady) return;
  try {
    const a = auth();
    await a.signOut(a.getAuth());
  } catch {
    // already signed out
  }
}
