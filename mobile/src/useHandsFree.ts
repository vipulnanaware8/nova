// Hands-free "Hey Nova" while the app is open.
// The phone records continuously, notices when someone starts and stops speaking (from the
// recorder's level meter), and sends just that clip to the PC. The PC transcribes it and only acts
// if it starts with "Hey Nova" - everything else is ignored.
import type { AudioRecorder, RecorderState } from 'expo-audio';
import { useCallback, useEffect, useRef, useState } from 'react';

const POLL_MS = 100;
const SPEECH_START_POLLS = 2;     // 0.2 s above the threshold = someone is speaking
const END_SILENCE_MS = 800;       // 0.8 s of quiet = they finished
const MAX_UTTERANCE_MS = 10_000;  // never send more than 10 s
const MIN_UTTERANCE_MS = 600;     // ignore coughs and clicks
const RESTART_AFTER_MS = 25_000;  // restart a quiet recording so files stay small
const FOLLOW_UP_MS = 8_000;       // after "Hey Nova" alone, the next sentence is the command

/** Start recording; if a previous session is still prepared, release it and try again. */
export async function startRecording(recorder: AudioRecorder) {
  try {
    await recorder.prepareToRecordAsync();
  } catch {
    try {
      await recorder.stop();
    } catch {
      // nothing to stop
    }
    await recorder.prepareToRecordAsync();
  }
  recorder.record();
}

type Phase = 'off' | 'waiting' | 'speech' | 'sending';

type Options = {
  enabled: boolean;   // hands-free switched on and a PC is connected
  blocked: boolean;   // manual mic in use, Nova speaking, or waiting for a reply
  recorder: AudioRecorder;
  state: RecorderState;
  /** Send the finished clip. `wake` = it must start with "Hey Nova" to count. */
  onUtterance: (uri: string, wake: boolean) => void;
};

export function useHandsFree({ enabled, blocked, recorder, state, onUtterance }: Options) {
  const [phase, setPhase] = useState<Phase>('off');
  const phaseRef = useRef<Phase>('off');
  const noise = useRef(-60);
  const loudPolls = useRef(0);
  const quietMs = useRef(0);
  const speechMs = useRef(0);
  const waitingMs = useRef(0);
  const followUpUntil = useRef(0);
  const busy = useRef(false);  // a start/stop call is in flight

  const go = useCallback((p: Phase) => {
    phaseRef.current = p;
    setPhase(p);
  }, []);

  const start = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      await startRecording(recorder);
      loudPolls.current = quietMs.current = speechMs.current = waitingMs.current = 0;
      go('waiting');
    } catch {
      go('off');
    } finally {
      busy.current = false;
    }
  }, [recorder, go]);

  /** Stop listening now (e.g. before the manual mic button records). Returns once stopped. */
  const stopNow = useCallback(async () => {
    if (phaseRef.current === 'waiting' || phaseRef.current === 'speech') {
      busy.current = true;
      try {
        await recorder.stop();
      } catch {
        // already stopped
      } finally {
        busy.current = false;
      }
    }
    go('off');
  }, [recorder, go]);

  /** PC heard "Hey Nova" with nothing after it: treat the next sentence as the command. */
  const expectCommand = useCallback(() => {
    followUpUntil.current = Date.now() + FOLLOW_UP_MS;
  }, []);

  /** PC answered (or ignored the clip): listening may resume. */
  const resume = useCallback(() => {
    if (phaseRef.current === 'sending') go('off');
  }, [go]);

  // Start / stop with the switches
  useEffect(() => {
    if (enabled && !blocked && phaseRef.current === 'off' && !state.isRecording) {
      start();
    } else if ((!enabled || blocked) && (phaseRef.current === 'waiting' || phaseRef.current === 'speech')) {
      stopNow();
    }
  }, [enabled, blocked, state.isRecording, start, stopNow]);

  // Never get stuck if the PC doesn't answer a clip (offline, dropped message)
  useEffect(() => {
    if (phase !== 'sending') return;
    const t = setTimeout(() => {
      if (phaseRef.current === 'sending') go('off');
    }, 15_000);
    return () => clearTimeout(t);
  }, [phase, go]);

  // React to the level meter
  useEffect(() => {
    const p = phaseRef.current;
    if ((p !== 'waiting' && p !== 'speech') || !state.isRecording || busy.current) return;
    const db = state.metering ?? -160;
    const threshold = Math.max(noise.current + 12, -45);

    if (p === 'waiting') {
      waitingMs.current += POLL_MS;
      // learn the room's background level: fall fast, rise slowly
      noise.current += (db - noise.current) * (db < noise.current ? 0.3 : 0.02);
      loudPolls.current = db > threshold ? loudPolls.current + 1 : 0;
      if (loudPolls.current >= SPEECH_START_POLLS) {
        speechMs.current = loudPolls.current * POLL_MS;
        quietMs.current = 0;
        go('speech');
      } else if (waitingMs.current >= RESTART_AFTER_MS) {
        busy.current = true;
        recorder.stop().catch(() => {}).finally(() => {
          busy.current = false;
          go('off');  // the start effect begins a fresh recording
        });
      }
      return;
    }

    // speech
    speechMs.current += POLL_MS;
    quietMs.current = db < threshold - 3 ? quietMs.current + POLL_MS : 0;
    if (quietMs.current >= END_SILENCE_MS || speechMs.current >= MAX_UTTERANCE_MS) {
      const long = speechMs.current - quietMs.current >= MIN_UTTERANCE_MS;
      busy.current = true;
      go(long ? 'sending' : 'off');
      recorder.stop().catch(() => {}).finally(() => {
        busy.current = false;
        const uri = recorder.uri;
        if (long && uri) {
          onUtterance(uri, Date.now() > followUpUntil.current);
          followUpUntil.current = 0;
        } else if (long) {
          go('off');
        }
      });
    }
  }, [state, recorder, go, onUtterance]);

  return { phase, stopNow, expectCommand, resume, listening: phase === 'waiting' || phase === 'speech' };
}
