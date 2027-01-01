import { URL } from 'node:url';

import { ORIGIN as LOCAL_ORIGIN } from './backend';
import type { DesktopSettings } from './settings';

export function normaliseOrigin(input: string): string | null {
	try {
		const url = new URL(input.includes('://') ? input : `http://${input}`);
		if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
		return url.origin;
	} catch {
		return null;
	}
}

export function isHomeNetworkAddress(address: string): boolean {
	const parts = address.split('.');
	if (parts.length !== 4 || parts.some((part) => !/^\d{1,3}$/.test(part))) return false;
	const [a, b] = parts.map(Number) as [number, number, number, number];
	if (a === 10) return true;
	if (a === 192) return b === 168;
	return a === 172 && b >= 16 && b <= 31;
}

export function plainHttpRefusal(origin: string): string | null {
	let url: URL;
	try {
		url = new URL(origin);
	} catch {
		return "That isn't a valid address.";
	}
	if (url.protocol === 'https:') return null;
	if (url.protocol !== 'http:') return "That isn't a valid address.";
	const host = url.hostname;
	const local =
		host === '[::1]' ||
		/^127\.\d+\.\d+\.\d+$/.test(host) ||
		isHomeNetworkAddress(host) ||
		(!host.startsWith('[') && !host.includes('.')) ||
		host.endsWith('.local');
	return local
		? null
		: 'That address is outside your network, so it needs to start with https://. You can only use http:// on your own network.';
}

export type Reach = 'local' | 'remote';

export function reachOf(settings: DesktopSettings, url: string): Reach | null {
	const origin = normaliseOrigin(url);
	if (origin === null) return null;
	if (origin === LOCAL_ORIGIN) return 'local';
	return trustedOrigins(settings).has(origin) ? 'remote' : null;
}

export function trustedOrigins(settings: DesktopSettings): Set<string> {
	const trusted = new Set<string>([LOCAL_ORIGIN]);
	for (const server of settings.servers) {
		const origin = normaliseOrigin(server.origin);
		if (origin !== null && plainHttpRefusal(origin) === null) trusted.add(origin);
	}
	return trusted;
}

export const SIFT_MARK_HEADER = 'x-sift';
export const SIFT_MARK_VALUE = '1';

export function shareAddress(host: string | null, port: number): string | null {
	return host === null ? null : `http://${host}:${port}`;
}

export function looksLikeSift(status: number, headers: Headers, body: string): string | null {
	if (headers.get(SIFT_MARK_HEADER) !== SIFT_MARK_VALUE) {
		return "Sift isn't running at that address. Check the address and port.";
	}
	if (status === 401) return null;
	if (!(status >= 200 && status < 300)) {
		return `Sift isn't running at that address (${status}). Check the address and port.`;
	}
	try {
		const parsed: unknown = JSON.parse(body);
		if (typeof parsed === 'object' && parsed !== null && 'status' in parsed) return null;
	} catch {}
	return "Sift isn't running at that address. Check the address and port.";
}

export const POPOUT_PATH = '/popout';

export function onPopoutPage(url: string): boolean {
	try {
		return new URL(url).pathname === POPOUT_PATH;
	} catch {
		return false;
	}
}

export function isTrusted(settings: DesktopSettings, url: string): boolean {
	return reachOf(settings, url) !== null;
}
