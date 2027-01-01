export interface Part {
	text: string;
	hit: boolean;
}

export function marks(text: string, needle: string): Part[] {
	const looking = needle.trim().toLowerCase();
	if (!looking || !text) return [{ text, hit: false }];

	const parts: Part[] = [];
	const hay = text.toLowerCase();
	let from = 0;

	for (;;) {
		const at = hay.indexOf(looking, from);
		if (at === -1) break;
		if (at > from) parts.push({ text: text.slice(from, at), hit: false });
		parts.push({ text: text.slice(at, at + looking.length), hit: true });
		from = at + looking.length;
	}

	if (from === 0) return [{ text, hit: false }];
	if (from < text.length) parts.push({ text: text.slice(from), hit: false });
	return parts;
}
