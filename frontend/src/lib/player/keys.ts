const claimed = new WeakSet<KeyboardEvent>();

export function claim(event: KeyboardEvent): void {
	claimed.add(event);
}

export function taken(event: KeyboardEvent): boolean {
	return claimed.has(event);
}
