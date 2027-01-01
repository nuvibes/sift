// SPDX-License-Identifier: AGPL-3.0-or-later

const MOST_A_PAGE = 200;

interface Page<T> {
	items: T[];
	total: number;
}

export async function readTo<P extends Page<unknown>>(
	read: (offset: number, limit: number) => Promise<P>,
	keyOf: (row: P['items'][number]) => string,
	wanted: number,
	{ from = 0, holding }: { from?: number; holding?: string } = {}
): Promise<P> {
	const found = new Map<string, P['items'][number]>();
	let offset = from;
	for (;;) {
		const limit = wanted > offset ? Math.min(MOST_A_PAGE, wanted - offset) : MOST_A_PAGE;
		const page = await read(offset, limit);
		for (const one of page.items) found.set(keyOf(one), one);
		offset += limit;
		const reached = holding === undefined || found.has(holding);
		if (offset >= page.total || (offset >= wanted && reached)) {
			return { ...page, items: [...found.values()] };
		}
	}
}
