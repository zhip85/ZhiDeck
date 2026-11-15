export type Status = 'in_progress' | 'handoff' | 'resolved' | 'abandoned'

/** The colour band of a quality score (OPS-002): 90 and up green, 75–89 yellow, below 75 red. */
export const qualityBand = (score: number) => (score >= 90 ? 'good' : score >= 75 ? 'ok' : 'bad')
