import { net, protocol } from 'electron';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';

import { doorResponse } from './door';
import { clientFiles } from './paths';

export const SHELL_SCHEME = 'sift-shell';
export const SHELL_ORIGIN = `${SHELL_SCHEME}://app`;

export function declareShellScheme(): void {
	protocol.registerSchemesAsPrivileged([
		{
			scheme: SHELL_SCHEME,
			privileges: { standard: true, secure: true, supportFetchAPI: true }
		}
	]);
}

export function serveShellPages(): void {
	const root = clientFiles();

	protocol.handle(SHELL_SCHEME, async (request) => {
		const url = new URL(request.url);
		if (url.host !== 'app') return new Response('Not found', { status: 404 });
		const door = doorResponse(url);
		if (door !== null) return door;

		const target = resolveWithin(root, url.pathname);
		if (target === null) return new Response('Not found', { status: 404 });
		return net.fetch(pathToFileURL(target).toString());
	});
}

export function resolveWithin(root: string, pathname: string): string | null {
	const decoded = safeDecode(pathname);
	if (decoded === null) return null;
	const resolvedRoot = path.resolve(root);
	const target = path.resolve(resolvedRoot, `.${decoded}`);
	const inside = target === resolvedRoot || target.startsWith(resolvedRoot + path.sep);
	if (!inside) return null;
	return path.extname(target) === '' ? path.join(resolvedRoot, 'index.html') : target;
}

function safeDecode(pathname: string): string | null {
	try {
		const decoded = decodeURIComponent(pathname);
		return decoded.includes('\0') ? null : decoded;
	} catch {
		return null;
	}
}
