// SPDX-License-Identifier: AGPL-3.0-or-later

export interface Placed {
	value: string;
	label: string;
	path?: string;
	disabled?: boolean;
}

interface Distinguished {
	value: string;
	label: string;
	detail?: string;
	disabled?: boolean;
}

function parentsOf(one: Placed): string[] {
	const parts = (one.path ?? '')
		.split('/')
		.map((part) => part.trim())
		.filter(Boolean);
	if (parts.length > 0 && parts[parts.length - 1] === one.label) parts.pop();
	return parts;
}

export function disambiguate(options: readonly Placed[]): Distinguished[] {
	const sharing = new Map<string, Placed[]>();
	for (const one of options) {
		const alike = sharing.get(one.label);
		if (alike) alike.push(one);
		else sharing.set(one.label, [one]);
	}

	return options.map((one) => {
		const bare: Distinguished = { value: one.value, label: one.label };
		if (one.disabled !== undefined) bare.disabled = one.disabled;

		const alike = sharing.get(one.label) ?? [];
		if (alike.length < 2) return bare;

		const mine = parentsOf(one);
		if (mine.length === 0) return bare;
		const others = alike.filter((other) => other !== one).map(parentsOf);

		for (let depth = 1; depth <= mine.length; depth += 1) {
			const tail = mine.slice(-depth).join('/');
			const claimed = others.some((other) => other.slice(-depth).join('/') === tail);
			if (!claimed) return { ...bare, detail: tail };
		}
		return { ...bare, detail: mine.join('/') };
	});
}

export function recentFirst<Option extends { value: string; label: string }>(
	options: readonly Option[],
	recent: readonly string[],
	kept: number
): Option[] {
	const byId = new Map(options.map((one) => [one.value, one]));
	const first: Option[] = [];
	for (const id of recent) {
		const found = byId.get(id);
		if (!found || first.includes(found)) continue;
		first.push(found);
		if (first.length >= kept) break;
	}
	const already = new Set(first);
	const rest = options
		.filter((one) => !already.has(one))
		.sort((one, other) => one.label.localeCompare(other.label, undefined, { sensitivity: 'base' }));
	return [...first, ...rest];
}
