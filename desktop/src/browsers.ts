import { execFile, spawn } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';

export interface Browser {
	id: string;
	name: string;
}

const CLIENTS = 'Software\\Clients\\StartMenuInternet';

const QUERY_TIMEOUT_MS = 5000;

export type Ask = (args: string[]) => Promise<string>;

const askRegistry: Ask = (args) =>
	new Promise((answer) => {
		execFile('reg.exe', args, { timeout: QUERY_TIMEOUT_MS, windowsHide: true }, (error, out) =>
			answer(error ? '' : out)
		);
	});

export function defaultValue(printed: string): string | null {
	const line = printed.split(/\r?\n/).find((one) => /\(Default\)/.test(one));
	if (line === undefined) return null;
	const match = line.match(/REG_(?:SZ|EXPAND_SZ)\s+(.*)$/);
	const value = match?.[1]?.trim();
	return value ? value : null;
}

export function executableFrom(command: string): string | null {
	const trimmed = command.trim();
	if (trimmed.startsWith('"')) {
		const end = trimmed.indexOf('"', 1);
		return end > 1 ? trimmed.slice(1, end) : null;
	}
	const exe = trimmed.match(/^(.*?\.exe)/i);
	return exe?.[1] ?? null;
}

export async function installed(ask: Ask = askRegistry): Promise<Browser[]> {
	if (process.platform !== 'win32') return [];
	const found = new Map<string, Browser>();

	for (const hive of ['HKLM', 'HKCU']) {
		for (const view of ['/reg:64', '/reg:32']) {
			const listing = await ask(['query', `${hive}\\${CLIENTS}`, view]);
			for (const line of listing.split(/\r?\n/)) {
				const subkey = line.trim();
				if (!subkey.toLowerCase().includes(CLIENTS.toLowerCase())) continue;
				// quirk: reg query lists the queried key itself among its subkeys
				if (subkey.toLowerCase().endsWith(CLIENTS.toLowerCase())) continue;

				const command = defaultValue(
					await ask(['query', `${subkey}\\shell\\open\\command`, '/ve', view])
				);
				const exe = command === null ? null : executableFrom(command);
				if (exe === null) continue;

				const shown = defaultValue(await ask(['query', subkey, '/ve', view]));
				const name = shown ?? subkey.split('\\').pop() ?? path.basename(exe);
				if (!found.has(exe.toLowerCase())) found.set(exe.toLowerCase(), { id: exe, name });
			}
		}
	}

	return [...found.values()].sort((a, b) => a.name.localeCompare(b.name));
}

export function isWebAddress(url: string): boolean {
	try {
		const scheme = new URL(url).protocol;
		return scheme === 'http:' || scheme === 'https:';
	} catch {
		return false;
	}
}

export function openIn(browser: string, url: string): boolean {
	if (!isWebAddress(url)) return false;
	if (!fs.existsSync(browser)) return false;
	try {
		const child = spawn(browser, [url], { detached: true, stdio: 'ignore' });
		// quirk: Node ends the whole process when a child process raises an error event nobody listens for
		child.on('error', () => {});
		child.unref();
		return true;
	} catch {
		return false;
	}
}
