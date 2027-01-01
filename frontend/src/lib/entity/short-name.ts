// SPDX-License-Identifier: AGPL-3.0-or-later

const MOST = 32;
const TAIL = 10;

export function shortName(name: string): string {
	const letters = Array.from(name);
	if (letters.length <= MOST) return name;
	return `${letters.slice(0, MOST - TAIL - 1).join('')}\u2026${letters.slice(-TAIL).join('')}`;
}
