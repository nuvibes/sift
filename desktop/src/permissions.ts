// quirk: Electron grants a page every permission that no handler refuses

import type { Session } from 'electron';

export const ALLOWED_PERMISSIONS: ReadonlySet<string> = new Set([
	'fullscreen',
	'clipboard-sanitized-write'
]);

export function mayHave(
	permission: string,
	url: string,
	trusted: (url: string) => boolean
): boolean {
	return ALLOWED_PERMISSIONS.has(permission) && trusted(url);
}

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
