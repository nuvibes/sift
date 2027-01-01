export function shuffled<T>(items: readonly T[]): T[] {
	const out = [...items];
	for (let at = out.length - 1; at > 0; at -= 1) {
		const swap = Math.floor(Math.random() * (at + 1));
		[out[at], out[swap]] = [out[swap], out[at]];
	}
	return out;
}
