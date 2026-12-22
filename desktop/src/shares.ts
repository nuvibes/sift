/* Which computers a path may name. */

import { isHomeNetworkAddress } from './origins';

/** A home-network address, a plain name of one label as Windows finds on the network, or a name
 *  under a suffix nobody can register publicly; never a public name, and never a WebDAV form
 *  (`host@SSL`, `host@8080`), which leaves over HTTP. */
export function isHomeNetworkHost(host: string): boolean {
	if (isHomeNetworkAddress(host)) return true;
	const labels = host.split('.');
	const last = labels.length > 1 ? labels.pop() : undefined;
	if (last !== undefined && !PRIVATE_SUFFIXES.has(last) && !host.endsWith('.home.arpa'))
		return false;
	if (host.endsWith('.home.arpa')) labels.pop();
	return (
		labels.length > 0 &&
		labels.every((label) => /^[a-z0-9][a-z0-9-]{0,62}$/i.test(label)) &&
		!/^(\d+|0x[0-9a-f]+)$/i.test(labels[0] ?? '')
	);
}

const PRIVATE_SUFFIXES = new Set(['local', 'lan', 'home', 'internal']);

/** A path that names another computer: `\\host\...`, `//host/...`, or a device path. */
export function isSharePath(path: string): boolean {
	return /^[\\/]{2}/.test(path);
}
