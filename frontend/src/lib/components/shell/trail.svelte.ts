import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';

class PageTrail {
	#owner: symbol | null = null;

	crumbs = $state<Crumb[]>([]);

	say(owner: symbol, crumbs: Crumb[]): void {
		this.#owner = owner;
		this.crumbs = crumbs;
	}

	unsay(owner: symbol): void {
		if (this.#owner !== owner) return;
		this.#owner = null;
		this.crumbs = [];
	}
}

export const pageTrail = new PageTrail();
