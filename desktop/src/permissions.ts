/* What a page may ask the browser for: what Sift's pages use, from a page this shell trusts, and
 * nothing else. Electron grants every permission it is not told about. */

import type { Session } from 'electron';

/** Full screen for the player, and writing a copied link or picture to the clipboard. */
export const ALLOWED_PERMISSIONS: ReadonlySet<string> = new Set([
	'fullscreen',
	'clipboard-sanitized-write'
]);

/** Whether a page at `url` may have `permission`. */
export function mayHave(
	permission: string,
	url: string,
	trusted: (url: string) => boolean
): boolean {
	return ALLOWED_PERMISSIONS.has(permission) && trusted(url);
}

/** Answer every request and check on `session` by `mayHave`. Called once, before any window. */
export function guardPermissions(session: Session, trusted: (url: string) => boolean): void {
	session.setPermissionRequestHandler((contents, permission, grant, details) => {
		const url = details.requestingUrl || contents?.getURL() || '';
		grant(mayHave(permission, url, trusted));
	});
	session.setPermissionCheckHandler((_contents, permission, origin, details) => {
		return mayHave(permission, details.requestingUrl || origin, trusted);
	});
	session.setDevicePermissionHandler(() => false);
}
