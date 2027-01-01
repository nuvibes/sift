export function applyFrozenOrder<T>(
	incoming: readonly T[],
	frozenKeys: readonly string[] | null,
	key: (item: T) => string
): T[] {
	if (frozenKeys === null) return [...incoming];

	const rank = new Map(frozenKeys.map((k, index) => [k, index]));

	return [...incoming].sort((a, b) => {
		const rankA = rank.get(key(a)) ?? Number.MAX_SAFE_INTEGER;
		const rankB = rank.get(key(b)) ?? Number.MAX_SAFE_INTEGER;
		return rankA - rankB;
	});
}
