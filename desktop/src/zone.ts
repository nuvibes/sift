import * as fs from 'node:fs';

import { originOf } from './originof';

export function zoneFor(url: string, local: string, page: string | null = null): string | null {
	const origin = originOf(url) ?? (page === null ? null : originOf(page));
	if (origin === local) return null;
	const from = origin === null ? '' : `HostUrl=${origin}/\r\n`;
	return `[ZoneTransfer]\r\nZoneId=3\r\n${from}`;
}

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
		return false;
	}
}
