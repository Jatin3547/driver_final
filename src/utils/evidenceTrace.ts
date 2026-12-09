// Local, opt-in diagnostics. Only pass evidence IDs, timing, counts, and errors here.
export function evidenceTrace(stage: string, details: Record<string, unknown> = {}) {
  if (import.meta.env.VITE_EVIDENCE_DIAGNOSTICS === 'true' || localStorage.getItem('fleetguard:evidence-debug') === '1') {
    console.info('[fleetguard:evidence]', { stage, ...details });
  }
}

