/* The mark Windows keeps on a file that came from another computer (its `Zone.Identifier` stream),
 * so the checks Windows makes on opening such a file still apply. */

import * as fs from 'node:fs';

/** The stream's text for a file fetched from `url`, or null when it came from `local`, this
 *  machine's own Sift. An address with no origin of its own (`data:`) is judged by `page`, the page
 *  that saved it. */
export function zoneFor(url: string, local: string, page: string | null = null): string | null {
	const origin = originOf(url) ?? (page === null ? null : originOf(page));
	if (origin === local) return null;
	const from = origin === null ? '' : `HostUrl=${origin}/\r\n`;
	return `[ZoneTransfer]\r\nZoneId=3\r\n${from}`;
}

function originOf(url: string): string | null {
	try {
		const origin = new URL(url).origin;
		return origin === 'null' ? null : origin;
	} catch {
		return null;
	}
}

/** Put the mark on `file`, unless it already has one; never fails the file over it. */
export function markFromElsewhere(
	file: string,
	zone: string | null,
	platform: NodeJS.Platform = process.platform
): boolean {
	if (zone === null || platform !== 'win32') return false;
	const stream = `${file}:Zone.Identifier`;
	try {
		if (fs.existsSync(stream)) return true;
		fs.writeFileSync(stream, zone);
		return true;
	} catch {
		/* A drive without streams (FAT, some shares) keeps the file unmarked. */
		return false;
	}
}
