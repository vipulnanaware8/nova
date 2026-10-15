// First run of Nova on the phone: ChatGPT-style login (Google, Microsoft, phone, email) and the Gemini key.
import { LinearGradient } from 'expo-linear-gradient';
import { useState } from 'react';
import { ActivityIndicator, Linking, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import NovaPhone from '../modules/nova-phone';
import { emailLogin, firebaseReady, googleLogin, microsoftLogin, phoneLogin, resetPassword, type OtpSession } from './firebaseAuth';
import { googleSignInStandalone, type GoogleProfile } from './googleSignIn';
import { FadeIn, GlassCard, Orb, PressScale, useTheme } from './ui';

export type Profile = GoogleProfile | { guest: true };

type Step = 'start' | 'password' | 'phone' | 'otp';

export function WelcomeScreen({ onDone }: { onDone: (p: Profile) => void }) {
  const { p } = useTheme();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [step, setStep] = useState<Step>('start');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [creating, setCreating] = useState(false);
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [otp, setOtp] = useState<OtpSession | null>(null);

  const attempt = async (fn: () => Promise<Profile | null>) => {
    setError('');
    setBusy(true);
    try {
      const profile = await fn();
      if (profile) onDone(profile);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const google = () => attempt(firebaseReady ? googleLogin : googleSignInStandalone);
  const microsoft = () => attempt(microsoftLogin);
  const sendCode = () => attempt(async () => {
    setOtp(await phoneLogin(phone));
    setStep('otp');
    return null;
  });
  const verify = () => attempt(async () => (otp ? otp.confirm(code) : null));
  const submitPassword = () => attempt(async () => {
    try {
      return await emailLogin(email, password, name, creating);
    } catch (e) {
      const c = (e as { code?: string }).code;
      if (!creating && (c === 'auth/invalid-credential' || c === 'auth/user-not-found')) {
        setCreating(true);
        throw new Error('No account matched — add your name and press Continue to create one (or go back if you mistyped).');
      }
      throw e;
    }
  });
  const forgot = () => attempt(async () => {
    await resetPassword(email);
    setError(`Password reset email sent to ${email}.`);
    return null;
  });
  const back = () => {
    setStep('start');
    setError('');
    setCreating(false);
  };

  const input = (value: string, set: (v: string) => void, placeholder: string,
                 extra: Partial<React.ComponentProps<typeof TextInput>> = {}) => (
    <TextInput style={[styles.input, { color: p.text, backgroundColor: p.input, borderColor: p.border, marginBottom: 10 }]}
      value={value} onChangeText={set} placeholder={placeholder} placeholderTextColor={p.muted}
      autoCapitalize="none" autoCorrect={false} {...extra} />
  );
  const primary = (label: string, onPress: () => void) => (
    <PressScale onPress={onPress} disabled={busy} style={[styles.pill, { backgroundColor: p.accent, borderColor: p.accent }]}>
      <Text style={styles.primaryText}>{label}</Text>
    </PressScale>
  );
  const option = (icon: React.ReactNode, label: string, onPress: () => void) => (
    <PressScale onPress={onPress} disabled={busy} style={[styles.pill, { backgroundColor: p.glass, borderColor: p.border }]}>
      {icon}
      <Text style={[styles.optionText, { color: p.text }]}>{label}</Text>
    </PressScale>
  );
  const title = step === 'password' ? (creating ? 'Create your account' : 'Enter your password')
    : step === 'phone' ? 'Your phone number' : step === 'otp' ? 'Enter the code' : 'Welcome to Nova';
  const subtitle = step === 'password' ? email : step === 'phone' ? "We'll text you a 6-digit code"
    : step === 'otp' ? `Sent to ${phone}` : 'Log in or sign up to continue';
  const continueEmail = () => {
    if (!email.includes('@')) {
      setError('Enter your email address.');
      return;
    }
    setStep('password');
    setError('');
  };

  return (
    <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
      <FadeIn style={{ alignItems: 'center', marginBottom: 26 }}>
        <Orb size={84} mode={busy ? 'thinking' : 'idle'} />
        <Text style={[styles.title, { color: p.text }]}>{title}</Text>
        <Text style={{ color: p.muted, textAlign: 'center' }}>{subtitle}</Text>
      </FadeIn>

      <FadeIn delay={80}>
        {step === 'start' ? (
          <>
            {option(<Text style={styles.gLogo}>G</Text>, 'Continue with Google', google)}
            {firebaseReady ? option(<MicrosoftLogo />, 'Continue with Microsoft', microsoft) : null}
            {firebaseReady ? option(<Text style={{ fontSize: 18 }}>📱</Text>, 'Continue with phone', () => { setStep('phone'); setError(''); }) : null}
            {firebaseReady ? (
              <>
                <View style={styles.orRow}>
                  <View style={[styles.line, { backgroundColor: p.border }]} />
                  <Text style={{ color: p.muted, fontSize: 13 }}>OR</Text>
                  <View style={[styles.line, { backgroundColor: p.border }]} />
                </View>
                {input(email, setEmail, 'Email address', { keyboardType: 'email-address', autoComplete: 'email' })}
                {primary('Continue', continueEmail)}
              </>
            ) : null}
          </>
        ) : step === 'password' ? (
          <>
            {input(password, setPassword, 'Password', { secureTextEntry: true, autoComplete: 'password' })}
            {creating ? input(name, setName, 'Your name', { autoCapitalize: 'words' }) : null}
            {primary('Continue', submitPassword)}
            {!creating ? (
              <Pressable onPress={forgot} style={styles.link} hitSlop={8}>
                <Text style={{ color: p.accent, fontWeight: '600' }}>Forgot password?</Text>
              </Pressable>
            ) : null}
          </>
        ) : step === 'phone' ? (
          <>
            {input(phone, setPhone, '+91 98765 43210', { keyboardType: 'phone-pad', autoComplete: 'tel' })}
            {primary('Send code', sendCode)}
          </>
        ) : (
          <>
            {input(code, setCode, '6-digit code', { keyboardType: 'number-pad', maxLength: 6, autoComplete: 'sms-otp' })}
            {primary('Verify', verify)}
          </>
        )}
        {step !== 'start' ? (
          <Pressable onPress={back} style={styles.link} hitSlop={8}>
            <Text style={{ color: p.accent, fontWeight: '600' }}>← Back</Text>
          </Pressable>
        ) : (
          <Pressable onPress={() => onDone({ guest: true })} style={styles.link} hitSlop={8}>
            <Text style={{ color: p.muted, fontWeight: '600' }}>Continue without an account</Text>
          </Pressable>
        )}
        {busy ? <ActivityIndicator color={p.accent} style={{ marginTop: 14 }} /> : null}
        {error ? <Text style={[styles.error, { color: error.startsWith('Password reset') ? p.ok : p.danger }]}>{error}</Text> : null}
      </FadeIn>
    </ScrollView>
  );
}

function MicrosoftLogo() {
  const square = (color: string) => <View style={{ width: 8, height: 8, backgroundColor: color }} />;
  return (
    <View style={{ width: 18, height: 18, flexDirection: 'row', flexWrap: 'wrap', gap: 2 }}>
      {square('#f35325')}{square('#81bc06')}{square('#05a6f0')}{square('#ffba08')}
    </View>
  );
}

export function KeyScreen({ onDone }: { onDone: () => void }) {
  const { p } = useTheme();
  const [key, setKey] = useState('');
  const [error, setError] = useState('');

  const save = () => {
    const k = key.trim();
    if (k.length < 20) {
      setError('That doesn\'t look like a Gemini API key.');
      return;
    }
    NovaPhone?.setGeminiKey(k);
    onDone();
  };

  return (
    <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
      <FadeIn style={{ alignItems: 'center', marginBottom: 22 }}>
        <Orb size={70} />
        <Text style={[styles.title, { color: p.text, fontSize: 26 }]}>{"Nova's brain"}</Text>
        <Text style={{ color: p.muted, textAlign: 'center' }}>
          Nova thinks with Google Gemini. Paste your free Gemini API key once - it stays encrypted on this phone.
        </Text>
      </FadeIn>
      <GlassCard style={styles.card} radius={24}>
        <TextInput
          style={[styles.input, { color: p.text, backgroundColor: p.input, borderColor: p.border }]}
          value={key}
          onChangeText={setKey}
          placeholder="Paste Gemini API key"
          placeholderTextColor={p.muted}
          autoCapitalize="none"
          autoCorrect={false}
          secureTextEntry
        />
        <Pressable onPress={() => Linking.openURL('https://aistudio.google.com/apikey')} hitSlop={8}>
          <Text style={[styles.hint, { color: p.accent }]}>Get a free key at aistudio.google.com/apikey</Text>
        </Pressable>
        {error ? <Text style={[styles.error, { color: p.danger }]}>{error}</Text> : null}
        <Pressable onPress={save} style={{ marginTop: 18 }}>
          <LinearGradient colors={['#7c5cff', '#4f8dff']} start={{ x: 0, y: 0 }} end={{ x: 1, y: 0 }} style={styles.button}>
            <Text style={styles.buttonText}>Start using Nova</Text>
          </LinearGradient>
        </Pressable>
      </GlassCard>
      <View style={{ height: 40 }} />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 24, paddingTop: 100 },
  pill: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 12, borderWidth: 1, borderRadius: 999,
          paddingVertical: 14, marginBottom: 10 },
  optionText: { fontSize: 16, fontWeight: '600' },
  primaryText: { color: '#fff', fontSize: 16, fontWeight: '700' },
  gLogo: { fontSize: 19, fontWeight: '800', color: '#4285F4' },
  orRow: { flexDirection: 'row', alignItems: 'center', gap: 12, marginVertical: 14 },
  line: { flex: 1, height: StyleSheet.hairlineWidth },
  link: { alignItems: 'center', paddingVertical: 12 },
  title: { fontSize: 30, fontWeight: '700', marginTop: 14, marginBottom: 6, textAlign: 'center' },
  card: { padding: 18 },
  google: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10,
    backgroundColor: '#ffffff', borderRadius: 14, paddingVertical: 14, borderWidth: 1, borderColor: '#dadce0',
  },
  googleG: { fontSize: 19, fontWeight: '800', color: '#4285F4' },
  googleText: { color: '#1f1f1f', fontWeight: '600', fontSize: 16 },
  hint: { fontSize: 12, marginTop: 10, textAlign: 'center' },
  skip: { alignItems: 'center', marginTop: 20, marginBottom: 4 },
  error: { marginTop: 14 },
  input: { borderWidth: 1, borderRadius: 14, paddingHorizontal: 14, paddingVertical: 12, fontSize: 16 },
  button: { borderRadius: 14, paddingVertical: 14, alignItems: 'center' },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 16 },
});
