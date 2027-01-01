let writing = 0;
let answeredAt = Number.NEGATIVE_INFINITY;

function pressed(): boolean {
	return (navigator as { userActivation?: { isActive: boolean } }).userActivation?.isActive ?? true;
}

export function writeSent(): boolean {
	if (!pressed()) return false;
	writing += 1;
	return true;
}

export function writeAnswered(counted: boolean): void {
	if (!counted) return;
	writing = Math.max(0, writing - 1);
	answeredAt = Date.now();
}

export function wroteJustNow(withinMs: number): boolean {
	const since = Date.now() - answeredAt;
	return writing > 0 || (since >= 0 && since < withinMs);
}
