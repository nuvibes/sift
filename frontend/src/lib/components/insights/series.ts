import { NEUTRAL, SHADES, type Series } from '$lib/components/charts/series';

import { KIND_WORDS } from '$lib/components/insights/words';

const PAINT: Record<string, string> = {
	video: SHADES[0],
	image: SHADES[1],
	gif: SHADES[2],
	theater: NEUTRAL,
	all: SHADES[1],
	added: SHADES[1]
};

const ORDER = ['video', 'image', 'gif', 'theater', 'all', 'added'];

export function seriesOf(kinds: Iterable<string>): Series[] {
	const named = new Set(kinds);
	const known = ORDER.filter((kind) => named.has(kind));
	const other = [...named].filter((kind) => !ORDER.includes(kind)).sort();
	return [...known, ...other].map((kind) => ({
		id: kind,
		label: KIND_WORDS[kind] ?? kind,
		paint: PAINT[kind] ?? NEUTRAL
	}));
}
