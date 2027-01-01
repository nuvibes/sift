import { api, ApiError } from '$lib/api/client';
import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';
import type { components } from '$lib/api/schema';

export const DIRECT = 'direct';

export const DEFAULT_SCOPE = '*';

export type Tunnel = components['schemas']['TunnelItem'];

export type SiteChoice = components['schemas']['SiteChoice'];

export type Found = components['schemas']['TunnelCheck'] | { refusal: string } | null;

type Routes = components['schemas']['RoutesResponse'];

export function addressOf(tunnel: Tunnel): string | null {
	return tunnel.up && tunnel.endpoint ? tunnel.endpoint : null;
}

export function addressPhrase(name: string, when: 'now' | 'then' = 'now'): string {
	return when === 'now'
		? `the address of the VPN server ${name} is connected to`
		: `the address of the VPN server ${name} was connected to`;
}

function reason(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return UNREACHABLE;
}

export class Tunnels {
	items = $state<Tunnel[]>([]);
	defaultRoute = $state<string>(DIRECT);
	siteRoutes = $state<Record<string, string>>({});
	sites = $state<SiteChoice[]>([]);
	loaded = $state(false);
	problem = $state<string | null>(null);
	importError = $state<string | undefined>(undefined);
	busy = $state(false);
	checks = $state<Record<string, Found>>({});

	async load(): Promise<void> {
		try {
			const [tunnels, routes] = await Promise.all([
				api.get<Tunnel[]>('/tunnels'),
				api.get<Routes>('/download-routes')
			]);
			this.items = tunnels;
			this.defaultRoute = routes.default;
			this.siteRoutes = routes.sites;
			this.sites = routes.available;
			this.problem = null;
		} catch (error) {
			this.problem = reason(error);
		}
		this.loaded = true;
	}

	tunnelFor(siteKey: string): Tunnel | null {
		const chosen = this.siteRoutes[siteKey] ?? this.defaultRoute;
		if (chosen === DIRECT) return null;
		return this.items.find((one) => one.id === chosen) ?? null;
	}

	isOrphaned(siteKey: string): boolean {
		const chosen = this.siteRoutes[siteKey];
		if (!chosen || chosen === DIRECT) return false;
		return !this.items.some((one) => one.id === chosen);
	}

	get defaultIsOrphaned(): boolean {
		return this.defaultRoute !== DIRECT && !this.items.some((one) => one.id === this.defaultRoute);
	}

	get tunneled(): { site: SiteChoice; tunnel: Tunnel }[] {
		return this.sites.flatMap((site) => {
			const tunnel = this.tunnelFor(site.key);
			return tunnel ? [{ site, tunnel }] : [];
		});
	}

	#watching: ReturnType<typeof setInterval> | null = null;

	get settling(): boolean {
		return this.items.some((tunnel) => tunnel.enabled && !tunnel.up);
	}

	follow(): void {
		whenChanged(settingChanges, () => void this.load());
	}

	watch(everyMs = 3000): () => void {
		this.#watching ??= setInterval(() => {
			if (this.settling) void this.load();
		}, everyMs);
		return () => this.unwatch();
	}

	unwatch(): void {
		if (this.#watching !== null) clearInterval(this.#watching);
		this.#watching = null;
	}

	async add(name: string, config: string): Promise<string | undefined> {
		this.busy = true;
		this.importError = undefined;
		try {
			await api.post('/tunnels', { body: { name, config } });
			await this.load();
			return undefined;
		} catch (error) {
			return reason(error);
		} finally {
			this.busy = false;
		}
	}

	async start(tunnel: Tunnel): Promise<string | undefined> {
		return this.act(() => api.post(`/tunnels/${tunnel.id}/start`, { body: {} }));
	}

	async stop(tunnel: Tunnel, now = false): Promise<string | undefined> {
		return this.act(() => api.post(`/tunnels/${tunnel.id}/stop`, { body: { now } }));
	}

	async remove(tunnel: Tunnel): Promise<string | undefined> {
		return this.act(() => api.del(`/tunnels/${tunnel.id}`));
	}

	async replaceConfig(tunnel: Tunnel, config: string): Promise<string | undefined> {
		return this.act(() => api.post(`/tunnels/${tunnel.id}/config`, { body: { config } }));
	}

	async rename(tunnel: Tunnel, name: string): Promise<string | undefined> {
		return this.act(() => api.patch(`/tunnels/${tunnel.id}`, { body: { name } }));
	}

	async route(scope: string, route: string): Promise<string | undefined> {
		return this.act(() => api.put(`/download-routes/${scope}`, { body: { route } }));
	}

	async check(tunnel: Tunnel): Promise<void> {
		this.checks[tunnel.id] = null;
		try {
			this.checks[tunnel.id] = await api.post<components['schemas']['TunnelCheck']>(
				`/tunnels/${tunnel.id}/check`
			);
		} catch (error) {
			this.checks[tunnel.id] = { refusal: reason(error) };
		}
	}

	async clearRoute(scope: string): Promise<string | undefined> {
		return this.act(() => api.del(`/download-routes/${scope}`));
	}

	private async act(call: () => Promise<unknown>): Promise<string | undefined> {
		this.busy = true;
		try {
			await call();
			await this.load();
			return undefined;
		} catch (error) {
			return reason(error);
		} finally {
			this.busy = false;
		}
	}
}
