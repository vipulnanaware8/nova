import { LinearGradient } from 'expo-linear-gradient';
import { useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import { ApiError, googleConfig, normalizeServer, signIn, signInWithGoogle, type Session } from './api';
import { googleIdToken, googleSignInAvailable } from './googleSignIn';
import { FadeIn, GlassCard, Orb, useTheme } from './ui';

export function SetupScreen({ onSignedIn }: { onSignedIn: (s: Session) => void }) {
  const { p } = useTheme();
  const [server, setServer] = useState('');
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (create: boolean) => {
    setError('');
    if (!server.trim() || !email.trim() || password.length < 8) {
      setError('Enter the server address, your email and a password of at least 8 characters.');
      return;
    }
    setBusy(true);
    try {
      onSignedIn(await signIn(normalizeServer(server), email.trim().toLowerCase(), password, name.trim(), create));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const withGoogle = async () => {
    setError('');
    if (!server.trim()) {
      setError('Enter the server address first (shown on your PC: Nova → Accounts → Phone link).');
      return;
    }
    setBusy(true);
    try {
      const url = normalizeServer(server);
      const cfg = await googleConfig(url);
      if (!cfg.enabled) {
        setError("Google sign-in isn't set up on the PC yet: Nova → Accounts → Phone link → Google client ID.");
        return;
      }
      const idToken = await googleIdToken(cfg.web_client_id);
      if (!idToken) return;  // backed out of the account picker
      onSignedIn(await signInWithGoogle(url, idToken));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const field = (label: string, value: string, set: (v: string) => void, placeholder: string,
                 extra: Partial<React.ComponentProps<typeof TextInput>> = {}) => (
    <>
      <Text style={[styles.label, { color: p.muted }]}>{label}</Text>
      <TextInput
        style={[styles.input, { color: p.text, backgroundColor: p.input, borderColor: p.border }]}
        value={value}
        onChangeText={set}
        placeholder={placeholder}
        placeholderTextColor={p.muted}
        autoCapitalize="none"
        autoCorrect={false}
        {...extra}
      />
    </>
  );

  return (
    <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
        <FadeIn style={{ alignItems: 'center', marginBottom: 22 }}>
          <Orb size={84} busy={busy} />
          <Text style={[styles.title, { color: p.text }]}>Nova</Text>
          <Text style={{ color: p.muted }}>{"Your PC's AI assistant, in your pocket"}</Text>
        </FadeIn>

        <FadeIn>
          <GlassCard style={styles.card} radius={24}>
            {field('Server address', server, setServer, 'http://192.168.1.20:8765', { keyboardType: 'url' })}
            <Text style={[styles.hint, { color: p.muted }]}>Shown on your PC: Nova → Accounts → Phone link.</Text>

            {googleSignInAvailable ? (
              <>
                <Pressable style={[styles.google, busy && { opacity: 0.6 }]} onPress={withGoogle} disabled={busy}>
                  <Text style={styles.googleG}>G</Text>
                  <Text style={styles.googleText}>Continue with Google</Text>
                </Pressable>
                <View style={styles.dividerRow}>
                  <View style={[styles.divider, { backgroundColor: p.border }]} />
                  <Text style={{ color: p.muted, fontSize: 12 }}>or use email</Text>
                  <View style={[styles.divider, { backgroundColor: p.border }]} />
                </View>
              </>
            ) : (
              <Text style={[styles.hint, { color: p.muted, marginTop: 12 }]}>
                {'"Continue with Google" appears in the installed Nova app (not in Expo Go).'}
              </Text>
            )}
            {field('Email', email, setEmail, 'you@example.com', { keyboardType: 'email-address' })}
            {field('Name (new accounts only)', name, setName, 'Your name', { autoCapitalize: 'words' })}
            {field('Password', password, setPassword, 'At least 8 characters', { secureTextEntry: true })}

            {error ? <Text style={[styles.error, { color: p.danger }]}>{error}</Text> : null}
            {busy ? (
              <ActivityIndicator color={p.accent} style={{ marginTop: 20 }} />
            ) : (
              <View style={styles.row}>
                <Pressable style={[styles.button, { borderWidth: 1, borderColor: p.border, backgroundColor: p.glass }]}
                  onPress={() => submit(true)}>
                  <Text style={{ color: p.text, fontWeight: '600', fontSize: 15 }}>Create account</Text>
                </Pressable>
                <Pressable style={{ flex: 1 }} onPress={() => submit(false)}>
                  <LinearGradient colors={['#7c5cff', '#4f8dff']} start={{ x: 0, y: 0 }} end={{ x: 1, y: 0 }}
                    style={[styles.button, { flex: undefined }]}>
                    <Text style={styles.buttonText}>Sign in</Text>
                  </LinearGradient>
                </Pressable>
              </View>
            )}
          </GlassCard>
        </FadeIn>
        <Text style={[styles.hint, { color: p.muted, textAlign: 'center', marginTop: 14 }]}>
          Use the same account you signed in with on the PC.
        </Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  container: { padding: 22, paddingTop: 72 },
  title: { fontSize: 34, fontWeight: '800', marginTop: 14 },
  card: { padding: 18 },
  label: { marginTop: 12, marginBottom: 6, fontSize: 13, fontWeight: '600' },
  input: { borderWidth: 1, borderRadius: 14, paddingHorizontal: 14, paddingVertical: 11, fontSize: 16 },
  hint: { fontSize: 12, marginTop: 6 },
  error: { marginTop: 14 },
  row: { flexDirection: 'row', gap: 10, marginTop: 22 },
  button: { flex: 1, borderRadius: 14, paddingVertical: 14, alignItems: 'center' },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  google: {
    marginTop: 18, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10,
    backgroundColor: '#ffffff', borderRadius: 14, paddingVertical: 13, borderWidth: 1, borderColor: '#dadce0',
  },
  googleG: { fontSize: 18, fontWeight: '800', color: '#4285F4' },
  googleText: { color: '#1f1f1f', fontWeight: '600', fontSize: 15 },
  dividerRow: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 18 },
  divider: { flex: 1, height: StyleSheet.hairlineWidth },
});
