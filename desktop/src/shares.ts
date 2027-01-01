import { isHomeNetworkAddress } from './origins';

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

export function isSharePath(path: string): boolean {
	return /^[\\/]{2}/.test(path);
}
