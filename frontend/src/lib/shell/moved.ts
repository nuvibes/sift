const MOVED: ReadonlyMap<string, string> = new Map([['platforms', 'sites']]);

export function movedAddress(segment: string): string | null {
	return MOVED.get(segment) ?? null;
}
