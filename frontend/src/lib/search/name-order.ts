export function nameKey(text: string): string {
	return text
		.normalize('NFKD')
		.replace(/\p{M}/gu, '')
		.toLowerCase()
		.split(/\s+/)
		.filter((word) => word !== '')
		.join(' ');
}

export function byName(one: { name: string }, other: { name: string }): number {
	const left = nameKey(one.name);
	const right = nameKey(other.name);
	if (left !== right) return left < right ? -1 : 1;
	return one.name < other.name ? -1 : one.name > other.name ? 1 : 0;
}
