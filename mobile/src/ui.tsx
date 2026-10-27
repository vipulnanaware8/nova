// Nova HUD kit: theme, the lit grid background, glass cards, the voice orb, thinking dots,
// press feedback (with haptics), waveform and fade-in. Same look as the desktop app and the website.
import * as Haptics from 'expo-haptics';
import { LinearGradient } from 'expo-linear-gradient';
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import {
  Animated, Easing, Pressable, StyleSheet, Text, useColorScheme, useWindowDimensions, View,
  type PressableProps, type StyleProp, type TextStyle, type ViewStyle,
} from 'react-native';

import { palettes, type Palette } from './theme';

export type ThemeChoice = 'system' | 'light' | 'dark';

type ThemeCtx = { p: Palette; choice: ThemeChoice; setChoice: (c: ThemeChoice) => void };
const Ctx = createContext<ThemeCtx>({ p: palettes.light, choice: 'system', setChoice: () => {} });

export function ThemeProvider({ choice, onChange, children }: {
  choice: ThemeChoice; onChange: (c: ThemeChoice) => void; children: ReactNode;
}) {
  const system = useColorScheme();
  const mode = choice === 'system' ? (system === 'dark' ? 'dark' : 'light') : choice;
  const value = useMemo(() => ({ p: palettes[mode], choice, setChoice: onChange }), [mode, choice, onChange]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useTheme = () => useContext(Ctx);

/** One pastel blob that drifts slowly in a loop. */
function Blob({ color, size, x, y, duration, opacity = 0.55 }: {
  color: string; size: number; x: number; y: number; duration: number; opacity?: number;
}) {
  const [t] = useState(() => new Animated.Value(0));
  useEffect(() => {
    const loop = Animated.loop(Animated.sequence([
      Animated.timing(t, { toValue: 1, duration, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
      Animated.timing(t, { toValue: 0, duration, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
    ]));
    loop.start();
    return () => loop.stop();
  }, [t, duration]);
  const translateX = t.interpolate({ inputRange: [0, 1], outputRange: [0, 50] });
  const translateY = t.interpolate({ inputRange: [0, 1], outputRange: [0, -40] });
  const scale = t.interpolate({ inputRange: [0, 1], outputRange: [1, 1.15] });
  return (
    <Animated.View style={{
      position: 'absolute', left: x, top: y, width: size, height: size, borderRadius: size / 2,
      backgroundColor: color, opacity, transform: [{ translateX }, { translateY }, { scale }],
    }} />
  );
}

/** The HUD grid, drawn with thin lines — the same one behind the desktop window. */
function Grid({ color, step = 46 }: { color: string; step?: number }) {
  const { width, height } = useWindowDimensions();
  const lines = [];
  for (let x = 0; x < width; x += step) {
    lines.push(<View key={`v${x}`} style={{ position: 'absolute', left: x, top: 0, bottom: 0, width: 1, backgroundColor: color }} />);
  }
  for (let y = 0; y < height; y += step) {
    lines.push(<View key={`h${y}`} style={{ position: 'absolute', top: y, left: 0, right: 0, height: 1, backgroundColor: color }} />);
  }
  return <>{lines}</>;
}

/** Nova's background: deep gradient, faint grid, and two lights that breathe behind it. */
export function GlassBackground({ children }: { children: ReactNode }) {
  const { p } = useTheme();
  const dark = p.mode === 'dark';
  return (
    <View style={{ flex: 1, backgroundColor: p.bg[0] }}>
      <View style={StyleSheet.absoluteFill} pointerEvents="none">
        <LinearGradient colors={p.bg} style={StyleSheet.absoluteFill} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} />
        <Blob color={p.blobs[0]} size={360} x={-110} y={-130} duration={9000} opacity={dark ? 0.16 : 0.5} />
        <Blob color={p.blobs[1]} size={320} x={170} y={430} duration={11000} opacity={dark ? 0.14 : 0.45} />
        <Grid color={dark ? 'rgba(90,210,255,0.045)' : 'rgba(10,110,170,0.05)'} />
      </View>
      {children}
    </View>
  );
}

/** Soft card: rounded, near-opaque, gentle shadow (iOS style). */
export function GlassCard({ children, style, strong, radius = 22 }: {
  children: ReactNode; style?: StyleProp<ViewStyle>; strong?: boolean; radius?: number;
}) {
  const { p } = useTheme();
  return (
    <View style={[{
      borderRadius: radius, backgroundColor: strong ? p.glassStrong : p.glass, borderWidth: StyleSheet.hairlineWidth,
      borderColor: p.border, shadowColor: p.shadow, shadowOpacity: p.mode === 'light' ? 0.08 : 0.4,
      shadowRadius: 18, shadowOffset: { width: 0, height: 6 }, elevation: 3,
    }, style]}>
      {children}
    </View>
  );
}

/** Button/press area that springs down a little and taps the haptic motor. */
export function PressScale({ children, style, onPress, haptic = true, ...rest }: PressableProps & {
  children: ReactNode; style?: StyleProp<ViewStyle>; haptic?: boolean;
}) {
  const [s] = useState(() => new Animated.Value(1));
  const to = (v: number) => Animated.spring(s, { toValue: v, useNativeDriver: true, speed: 40, bounciness: 6 }).start();
  return (
    <Pressable
      {...rest}
      onPressIn={() => to(0.95)}
      onPressOut={() => to(1)}
      onPress={(e) => {
        if (haptic) Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
        onPress?.(e);
      }}>
      <Animated.View style={[style, { transform: [{ scale: s }] }]}>{children}</Animated.View>
    </Pressable>
  );
}

export type OrbMode = 'idle' | 'listening' | 'thinking' | 'speaking';

/** Nova's orb: breathes when idle, swells with the voice, swirls while thinking, pulses while speaking. */
export function Orb({ size = 40, busy = false, mode, level = 0 }: {
  size?: number; busy?: boolean; mode?: OrbMode; level?: number;
}) {
  const { p } = useTheme();
  const m: OrbMode = mode ?? (busy ? 'thinking' : 'idle');
  const [breath] = useState(() => new Animated.Value(0));
  const [spin] = useState(() => new Animated.Value(0));
  const [voice] = useState(() => new Animated.Value(0));
  useEffect(() => {
    const speed = m === 'speaking' ? 420 : m === 'listening' ? 900 : 2200;
    const loop = Animated.loop(Animated.sequence([
      Animated.timing(breath, { toValue: 1, duration: speed, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
      Animated.timing(breath, { toValue: 0, duration: speed, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
    ]));
    loop.start();
    return () => loop.stop();
  }, [m, breath]);
  useEffect(() => {
    if (m !== 'thinking') return;
    spin.setValue(0);
    const loop = Animated.loop(Animated.timing(spin, { toValue: 1, duration: 1400, easing: Easing.linear, useNativeDriver: true }));
    loop.start();
    return () => loop.stop();
  }, [m, spin]);
  useEffect(() => {
    Animated.spring(voice, { toValue: m === 'listening' ? Math.min(1, level) : 0, useNativeDriver: true, speed: 30, bounciness: 4 }).start();
  }, [level, m, voice]);
  const amp = m === 'idle' ? 0.04 : m === 'speaking' ? 0.1 : 0.06;
  const scale = Animated.add(
    breath.interpolate({ inputRange: [0, 1], outputRange: [1, 1 + amp] }),
    voice.interpolate({ inputRange: [0, 1], outputRange: [0, 0.28] }),
  );
  const rotate = spin.interpolate({ inputRange: [0, 1], outputRange: ['0deg', '360deg'] });
  const glow = breath.interpolate({ inputRange: [0, 1], outputRange: [0.35, 0.7] });
  return (
    <View style={{ width: size * 1.4, height: size * 1.4, alignItems: 'center', justifyContent: 'center' }}>
      <Animated.View style={{
        position: 'absolute', width: size * 1.35, height: size * 1.35, borderRadius: size, opacity: glow,
        backgroundColor: p.accent2, transform: [{ scale }],
      }} />
      <Animated.View style={{ width: size, height: size, transform: [{ scale }, { rotate }] }}>
        <LinearGradient
          colors={['#ffffff', p.accent2, p.accent, '#bf5af2']}
          locations={[0, 0.3, 0.75, 1]}
          start={{ x: 0.15, y: 0.1 }}
          end={{ x: 0.95, y: 0.95 }}
          style={{ width: size, height: size, borderRadius: size / 2 }}
        />
      </Animated.View>
    </View>
  );
}

/** Reveals text word by word (Nova "typing"); calls onDone when finished. */
export function TypingText({ text, style, animate = true }: { text: string; style?: StyleProp<TextStyle>; animate?: boolean }) {
  const words = useMemo(() => text.split(/(\s+)/), [text]);
  const [shown, setShown] = useState(animate ? 0 : words.length);
  useEffect(() => {
    if (!animate) return;
    const t = setInterval(() => setShown((n) => {
      if (n >= words.length) {
        clearInterval(t);
        return n;
      }
      return n + 2;  // a word plus its space
    }), 35);
    return () => clearInterval(t);
  }, [animate, words.length]);
  return <Text style={style}>{animate ? words.slice(0, shown).join('') : text}</Text>;
}

/** Three bouncing dots in a bubble while Nova thinks. */
export function ThinkingDots() {
  const { p } = useTheme();
  const [t] = useState(() => new Animated.Value(0));
  useEffect(() => {
    const loop = Animated.loop(Animated.timing(t, { toValue: 1, duration: 1100, easing: Easing.linear, useNativeDriver: true }));
    loop.start();
    return () => loop.stop();
  }, [t]);
  return (
    <View style={{ flexDirection: 'row', gap: 5, paddingVertical: 4 }}>
      {[0, 1, 2].map((i) => {
        const start = i * 0.2;
        const y = t.interpolate({ inputRange: [0, start, start + 0.2, start + 0.4, 1], outputRange: [0, 0, -5, 0, 0] });
        const o = t.interpolate({ inputRange: [0, start, start + 0.2, start + 0.4, 1], outputRange: [0.35, 0.35, 1, 0.35, 0.35] });
        return <Animated.View key={i} style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: p.muted, opacity: o, transform: [{ translateY: y }] }} />;
      })}
    </View>
  );
}

/** Live bars that move with the voice. `level` is 0..1. */
export function Waveform({ level, active, bars = 24, height = 36 }: {
  level: number; active: boolean; bars?: number; height?: number;
}) {
  const { p } = useTheme();
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now() / 1000), 90);
    return () => clearInterval(t);
  }, [active]);
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', height, gap: 3 }}>
      {Array.from({ length: bars }, (_, i) => {
        const wobble = 0.5 + 0.5 * Math.sin(now * 8 + i * 0.9);
        const h = active ? 4 + (height - 4) * Math.min(1, level * (0.4 + 0.6 * wobble)) : 4;
        return (
          <View key={i} style={{ width: 3, height: h, borderRadius: 2, backgroundColor: i % 2 ? p.accent2 : p.accent }} />
        );
      })}
    </View>
  );
}

/** Springs children in (fade + slide up + slight scale) when they first appear. */
export function FadeIn({ children, style, delay = 0 }: { children: ReactNode; style?: StyleProp<ViewStyle>; delay?: number }) {
  const [a] = useState(() => new Animated.Value(0));
  useEffect(() => {
    Animated.spring(a, { toValue: 1, delay, useNativeDriver: true, speed: 14, bounciness: 6 }).start();
  }, [a, delay]);
  return (
    <Animated.View style={[style, {
      opacity: a,
      transform: [
        { translateY: a.interpolate({ inputRange: [0, 1], outputRange: [14, 0] }) },
        { scale: a.interpolate({ inputRange: [0, 1], outputRange: [0.97, 1] }) },
      ],
    }]}>
      {children}
    </Animated.View>
  );
}
