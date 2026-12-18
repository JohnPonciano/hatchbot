export function clamp(value: unknown, low: number, high: number): number {
  const parsed = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(parsed)) return low
  return Math.min(Math.max(parsed, low), high)
}

export function sleep(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms))
}

export function between(low: number, high: number): number {
  return low + Math.random() * (high - low)
}

export async function suppress<T>(action: () => Promise<T>): Promise<T | undefined> {
  try {
    return await action()
  } catch {
    return undefined
  }
}
