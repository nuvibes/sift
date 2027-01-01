import { ApiError, api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { bridge } from '$lib/bridge';
import { serverBootId } from '$lib/shell/health';
import { session } from '$lib/shell/session.svelte';
import { followSwitch } from '$lib/settings-ui/follow-switch';

export type ServerDesktop = components['schemas']['DesktopView'];
export type ServerFirewall = components['schemas']['FirewallView'];
type ServerTaken = components['schemas']['ActTaken'];
export type ServerStorage = components['schemas']['StorageView'];
type ServerUpdate = components['schemas']['UpdateTaken'];
type ServerAppLog = components['schemas']['AppLog'];
type ServerLibraries = components['schemas']['RememberedLibraries'];

export async function thisDevice(): Promise<string | null> {
	try {
		return await bridge.machineName();
	} catch {
		return null;
	}
}

function naming<O extends object>(options: O, device: string | null): O {
	return device ? { ...options, query: { device } } : options;
}

async function adminRead<T>(read: () => Promise<T>): Promise<T | null> {
	if (session.viewer && !session.isAdmin) return null;
	try {
		return await read();
	} catch {
		return null;
	}
}

export function readServerDesktop(): Promise<ServerDesktop | null> {
	return adminRead(() => api.get('/desktop'));
}

export function offersServer(desk: ServerDesktop | null): desk is ServerDesktop {
	return desk?.has_app === true;
}

export function reachesServer(desk: ServerDesktop | null): desk is ServerDesktop {
	return offersServer(desk) && !(bridge.canStartWithWindows() && bridge.canRestartApp());
}

export async function setServerStartsWithWindows(on: boolean): Promise<ServerDesktop> {
	return api.put('/desktop/start-with-windows', naming({ body: { on } }, await thisDevice()));
}

export function readServerFirewall(): Promise<ServerFirewall | null> {
	return adminRead(() => api.get('/desktop/firewall'));
}

export async function openServerFirewall(scope: 'private' | 'any'): Promise<ServerFirewall> {
	return api.post('/desktop/firewall', naming({ body: { scope } }, await thisDevice()));
}

type RestartOutcome = { ok: true } | { ok: false; problem: string };

export async function restartServer(
	cannot: string,
	slow: string,
	wait: Parameters<typeof followSwitch>[1] = {}
): Promise<RestartOutcome> {
	const before = await serverBootId();
	const device = await thisDevice();
	try {
		if (device) await api.post('/performance/restart', { query: { device } });
		else await api.post('/performance/restart');
	} catch (error) {
		return {
			ok: false,
			problem: error instanceof ApiError ? (error.detail ?? error.message) : cannot
		};
	}
	return (await followSwitch(before, wait)) ? { ok: true } : { ok: false, problem: slow };
}

export type Wait = Parameters<typeof followSwitch>[1];

type ActOutcome = { ok: true } | { ok: false; problem: string; refused: boolean };

export async function actThere(
	ask: () => Promise<ServerTaken>,
	cannot: string,
	slow: string,
	wait: Wait = {}
): Promise<ActOutcome> {
	const before = await serverBootId();
	let taken: ServerTaken;
	try {
		taken = await ask();
	} catch (error) {
		return {
			ok: false,
			refused: true,
			problem: error instanceof ApiError ? (error.detail ?? error.message) : cannot
		};
	}
	if (!taken.ok) return { ok: false, refused: true, problem: taken.refusal ?? cannot };
	return (await followSwitch(before, wait))
		? { ok: true }
		: { ok: false, refused: false, problem: slow };
}

export async function setServerSharing(on: boolean): Promise<ServerTaken> {
	return api.put('/desktop/sharing', naming({ body: { on } }, await thisDevice()));
}

export function readServerStorage(): Promise<ServerStorage | null> {
	return adminRead(() => api.get('/desktop/storage'));
}

export async function moveServerStorage(folder: string): Promise<ServerTaken> {
	return api.post('/desktop/storage/move', naming({ body: { folder } }, await thisDevice()));
}

export async function updateServer(): Promise<ServerUpdate> {
	const device = await thisDevice();
	return device ? api.post('/desktop/update', { query: { device } }) : api.post('/desktop/update');
}

export function readServerAppLog(lines: number): Promise<ServerAppLog> {
	return api.get('/desktop/log', { query: { lines: String(lines) } });
}

export function readServerLibraries(): Promise<ServerLibraries | null> {
	return adminRead(() => api.get('/desktop/libraries'));
}

export async function openServerLibrary(dataDir: string): Promise<ServerTaken> {
	return api.post(
		'/desktop/libraries/open',
		naming({ body: { data_dir: dataDir } }, await thisDevice())
	);
}
