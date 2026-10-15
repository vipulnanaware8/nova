// Safety net: if a screen crashes, show a friendly card with "Try again" instead of a blank/closed app.
import { Component, type ReactNode } from 'react';
import { Pressable, Text, View } from 'react-native';

export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error('Nova screen crashed', error);  // shows in `adb logcat` (ReactNativeJS)
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', padding: 28, backgroundColor: '#000' }}>
        <Text style={{ color: '#f2f2f7', fontSize: 22, fontWeight: '700', marginBottom: 8 }}>Something went wrong</Text>
        <Text style={{ color: '#8e8e93', textAlign: 'center', marginBottom: 22 }}>{this.state.error.message}</Text>
        <Pressable onPress={() => this.setState({ error: null })}
          style={{ backgroundColor: '#5e5ce6', borderRadius: 999, paddingHorizontal: 26, paddingVertical: 12 }}>
          <Text style={{ color: '#fff', fontWeight: '700', fontSize: 16 }}>Try again</Text>
        </Pressable>
      </View>
    );
  }
}
