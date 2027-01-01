import { api, ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
import type { components } from '$lib/api/schema';
import type { CookieRow, CookiesChecked, CookiesRead } from '$lib/components/downloads/cookies';

export type Connection = CookieRow;

type SupportedSite = components['schemas']['SupportedSite'];

export class Connections {
	items = $state<CookieRow[]>([]);
	loaded = $state(false);
	problem = $state<string | null>(null);
	saveError = $state<string | undefined>(undefined);
	busy = $state(false);

	sites = $state<SupportedSite[]>([]);

	follow(): void {
		whenChanged(settingChanges, () => {
			if (this.loaded) void this.load();
		});
	}

	async load(): Promise<void> {
		try {
			const [items, sites] = await Promise.all([
				api.get<CookieRow[]>('/site-connections'),
				api.get<SupportedSite[]>('/supported-sites')
			]);
			this.items = items;
			this.sites = sites;
			this.problem = null;
		} catch (error) {
			this.problem = error instanceof ApiError ? error.message : UNREACHABLE;
		}
		this.loaded = true;
	}

	async save(site: string, cookie: string): Promise<string | undefined> {
		this.busy = true;
		this.saveError = undefined;
		try {
			await api.post<components['schemas']['SavedConnection']>('/site-connections', {
				body: { site, cookie }
			});
			await this.load();
			return undefined;
		} catch (error) {
			this.saveError = error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
			return this.saveError;
		} finally {
			this.busy = false;
		}
	}

	async preview(site: string, cookie: string): Promise<CookiesRead | null> {
		try {
			return await api.post<CookiesRead>('/site-connections/preview', {
				body: { site, cookie }
			});
		} catch (error) {
			if (error instanceof ApiError && error.status === 400) {
				const refused = error.detail ?? undefined;
				return { cookies: 0, domains: [], expires_at: null, expired: false, refused };
			}
			return null;
		}
	}

	async check(id: string): Promise<CookiesChecked> {
		this.busy = true;
		try {
			const answer = await api.post<CookiesChecked>(`/site-connections/${id}/check`);
			await this.load();
			return answer;
		} catch (error) {
			return {
				accepted: false,
				said: error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE
			};
		} finally {
			this.busy = false;
		}
	}

	get rows(): { row: CookieRow; name: string }[] {
		const saved = this.items.map((item) => {
			const known = siteFor(item.site, this.sites);
			return {
				row: known ? { ...item, site: known.key } : item,
				name: known?.name ?? item.site
			};
		});
		const have = new Set(saved.map((entry) => folded(entry.row.site)));
		const rest = this.sites
			.filter((site) => !have.has(folded(site.key)))
			.map((site) => ({
				row: {
					id: '',
					site: site.key,
					state: 'none' as const,
					expires_at: null,
					expires_last: null,
					last_used_at: null,
					status: null,
					updated_at: null
				},
				name: site.name
			}))
			.sort((one, other) => one.name.localeCompare(other.name));
		return [...saved, ...rest];
	}

	async remove(connection: CookieRow): Promise<string | undefined> {
		this.busy = true;
		try {
			await api.del(`/site-connections/${connection.id}`);
			await this.load();
			return undefined;
		} catch (error) {
			return error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
		} finally {
			this.busy = false;
		}
	}
}

export function nameOf(key: string, sites: readonly SupportedSite[]): string {
	return siteFor(key, sites)?.name ?? key;
}

function folded(word: string): string {
	return word.trim().toLowerCase();
}

function siteFor(word: string, sites: readonly SupportedSite[]): SupportedSite | undefined {
	const wanted = folded(word);
	return sites.find((site) => folded(site.key) === wanted || folded(site.name) === wanted);
}
