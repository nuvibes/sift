/* What a page may ask the browser for. */

import { describe, expect, it } from 'vitest';

import { ALLOWED_PERMISSIONS, guardPermissions, mayHave } from './permissions';

const SIFT = 'http://127.0.0.1:5171';
const trusted = (url: string): boolean => url.startsWith(SIFT);

describe('a permission', () => {
	it('is what Sift uses, from a page this shell trusts', () => {
		expect([...ALLOWED_PERMISSIONS].sort()).toEqual(['clipboard-sanitized-write', 'fullscreen']);
		expect(mayHave('fullscreen', `${SIFT}/theater`, trusted)).toBe(true);
		expect(mayHave('clipboard-sanitized-write', `${SIFT}/browse`, trusted)).toBe(true);
	});

	it.each([
		'media',
		'geolocation',
		'notifications',
		'clipboard-read',
		'pointerLock',
		'openExternal',
		'hid'
	])('is never %s', (permission) => {
		expect(mayHave(permission, `${SIFT}/browse`, trusted)).toBe(false);
	});

	it('is nothing at all for a page this shell does not trust', () => {
		expect(mayHave('fullscreen', 'https://example.com/', trusted)).toBe(false);
	});

	it('is answered the same way for a request and a check, and no device is ever granted', () => {
		const set: Record<string, (...args: never[]) => unknown> = {};
		const session = {
			setPermissionRequestHandler: (handler: (...args: never[]) => unknown) =>
				(set.request = handler),
			setPermissionCheckHandler: (handler: (...args: never[]) => unknown) => (set.check = handler),
			setDevicePermissionHandler: (handler: (...args: never[]) => unknown) => (set.device = handler)
		};
		guardPermissions(session as never, trusted);
		const request = set.request as unknown as (
			contents: { getURL(): string } | null,
			permission: string,
			grant: (ok: boolean) => void,
			details: { requestingUrl?: string }
		) => void;
		const answers: boolean[] = [];
		request(null, 'fullscreen', (ok) => answers.push(ok), { requestingUrl: `${SIFT}/theater` });
		request(null, 'media', (ok) => answers.push(ok), { requestingUrl: `${SIFT}/theater` });
		request({ getURL: () => `${SIFT}/x` }, 'fullscreen', (ok) => answers.push(ok), {});
		expect(answers).toEqual([true, false, true]);
		const check = set.check as unknown as (
			contents: null,
			permission: string,
			origin: string,
			details: { requestingUrl?: string }
		) => boolean;
		expect(check(null, 'clipboard-sanitized-write', SIFT, {})).toBe(true);
		expect(check(null, 'notifications', SIFT, {})).toBe(false);
		expect((set.device as unknown as () => boolean)()).toBe(false);
	});
});
