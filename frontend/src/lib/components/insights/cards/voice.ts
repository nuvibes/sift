const KEY =
	/\d+(?:[,.:]\d+)*(?:\s(?:AM|PM|hours?|minutes?|min|h|files?|views?|times?|days?|weeks?|people|Sites?)\b)?/g;

export function keyWords(text: string): { text: string; key: boolean }[] {
	const parts: { text: string; key: boolean }[] = [];
	let from = 0;
	for (const found of text.matchAll(KEY)) {
		if (found.index > from) parts.push({ text: text.slice(from, found.index), key: false });
		parts.push({ text: found[0], key: true });
		from = found.index + found[0].length;
	}
	if (from < text.length) parts.push({ text: text.slice(from), key: false });
	return parts;
}
