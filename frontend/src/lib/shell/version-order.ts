// SPDX-License-Identifier: AGPL-3.0-or-later

const SHAPE = /^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$/;

export function isNewer(candidate: string, running: string): boolean {
	const later = SHAPE.exec(candidate.trim());
	const now = SHAPE.exec(running.trim());
	if (later === null || now === null) return false;
	for (let i = 1; i <= 3; i += 1) {
		const difference = Number(later[i]) - Number(now[i]);
		if (difference !== 0) return difference > 0;
	}
	if (later[4] === now[4]) return false;
	if (later[4] === undefined) return true;
	if (now[4] === undefined) return false;
	return later[4] > now[4];
}
