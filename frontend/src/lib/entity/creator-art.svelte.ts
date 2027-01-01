import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { arrivals, downloadChanges } from '$lib/library/changes.svelte';

class CreatorArt {
	#names = $state<Set<string> | null>(null);
	#asking: Promise<void> | null = null;
	#stale = false;

	constructor() {
		arrivals.subscribe(() => (this.#stale = true));
		downloadChanges.subscribe(() => (this.#stale = true));
	}

	has(name: string): boolean {
		if (this.#names === null || this.#stale) void this.load();
		if (this.#names === null) return false;
		return this.#names.has(name.trim().toLowerCase());
	}

	load(): Promise<void> {
		if (this.#stale) {
			this.#stale = false;
			this.#asking = null;
		}
		this.#asking ??= api
			.get<components['schemas']['CreatorsWithArt']>('/creator-art')
			.then((answer) => {
				this.#names = new Set(answer.usernames.map((username) => username.trim().toLowerCase()));
			})
			.catch(() => {
				this.#names = new Set();
			});
		return this.#asking;
	}
}

export const creatorArt = new CreatorArt();

export function usernameArt(one: {
	username: string;
	site_name?: string | null;
	url?: string | null;
}): string | null {
	const handle = one.username.trim();
	if (!handle || !one.site_name || !creatorArt.has(handle)) return null;
	const asked = new URLSearchParams({ site: one.site_name });
	if (one.url) asked.set('address', one.url);
	return `/api/creator-art/${encodeURIComponent(handle)}?${asked.toString()}`;
}
