// Synthesized two-tone alert chime via the Web Audio API -- no audio
// asset to ship/license, consistent with this app's "avoid unnecessary
// dependencies" style elsewhere (FullscreenToggle's native Fullscreen
// API, PendingQueue's native image lightbox). A single shared
// AudioContext is reused across calls; browsers block it from making
// sound until the user has interacted with the page at least once (a nav
// click, typing in a filter, etc.) -- that's a browser policy, not a bug
// here, so a blocked/failed attempt is swallowed silently rather than
// surfaced as an error. The visual unread badge is the alert of record;
// sound is a bonus when the browser allows it.

let ctx: AudioContext | null = null;

export function playAlertSound() {
  try {
    const AudioCtx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    ctx ??= new AudioCtx();
    if (ctx.state === "suspended") ctx.resume().catch(() => {});

    const now = ctx.currentTime;
    const tones: [frequency: number, startOffset: number][] = [
      [880, 0],
      [1175, 0.12],
    ];
    for (const [freq, offset] of tones) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, now + offset);
      gain.gain.exponentialRampToValueAtTime(0.22, now + offset + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + offset + 0.2);
      osc.connect(gain).connect(ctx.destination);
      osc.start(now + offset);
      osc.stop(now + offset + 0.22);
    }
  } catch {
    // Web Audio unsupported/blocked -- the unread badge still carries the alert.
  }
}
