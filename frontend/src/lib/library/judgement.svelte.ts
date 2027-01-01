import { untrack } from 'svelte';

import { api, type ApiPath } from '$lib/api/client';
import { announceRefusal } from '$lib/library/bulk';

import { assetState, onAssetStateChange } from '$lib/library/changes.svelte';
import type { components } from '$lib/api/schema';
import type { AssetOpinion } from '$lib/library/changes.svelte';

export type Judgement = Pick<AssetOpinion, 'favorite' | 'rating'>;

export interface Subject extends Judgement {
	id: string;
}

interface Judged {
	readonly favorite: boolean;
	readonly rating: number | null;
	setFavorite(next: boolean): void;
	setRating(next: number | null): void;
}

export function judge(subject: () => Subject): Judged {
	let pending = $state<Judgement | null>(null);

	let held = untrack(() => subject().id);

	$effect(() => {
		const now = subject().id;
		untrack(() => {
			if (now === held) return;
			held = now;
			pending = null;
		});
	});

	onAssetStateChange((state) => {
		if (state.asset_id !== subject().id) return;
		pending = { favorite: state.favorite, rating: state.rating };
	});

	const shown = $derived({
		favorite: (pending ?? subject()).favorite,
		rating: (pending ?? subject()).rating ?? null
	});

	async function write(
		address: (id: string) => ApiPath,
		body: Record<string, unknown>,
		optimistic: Judgement
	) {
		const id = subject().id;
		pending = optimistic;
		try {
			const state = await api.put<AssetOpinion>(address(id), { body });
			if (id === subject().id) pending = state;
			assetState.changed(state);
		} catch (caught) {
			if (id === subject().id) pending = null;
			announceRefusal(caught);
		}
	}

	return {
		get favorite() {
			return shown.favorite;
		},
		get rating() {
			return shown.rating;
		},
		setFavorite(next: boolean) {
			void write(
				(id) => `/assets/${id}/favorite`,
				{ favorite: next },
				{ favorite: next, rating: shown.rating }
			);
		},
		setRating(next: number | null) {
			void write(
				(id) => `/assets/${id}/rating`,
				{ rating: next },
				{ favorite: shown.favorite, rating: next }
			);
		}
	};
}

export interface Counted {
	id: string;
	o_count: number;
}

interface Tallied {
	readonly count: number;
	more(): void;
	less(): void;
	clear(): void;
}

export function tally(subject: () => Counted): Tallied {
	let pending = $state<number | null>(null);

	let held = untrack(() => subject().id);

	$effect(() => {
		const now = subject().id;
		untrack(() => {
			if (now === held) return;
			held = now;
			pending = null;
		});
	});

	onAssetStateChange((state) => {
		if (state.asset_id !== subject().id) return;
		pending = state.o_count;
	});

	const shown = $derived(pending ?? subject().o_count);

	async function press(change: 'up' | 'down' | 'reset', optimistic: number) {
		const id = subject().id;
		pending = optimistic;
		try {
			const state = await api.put<AssetOpinion>(`/assets/${id}/o-count`, { body: { change } });
			if (id === subject().id) pending = state.o_count;
			assetState.changed(state);
		} catch (caught) {
			if (id === subject().id) pending = null;
			announceRefusal(caught);
		}
	}

	return {
		get count() {
			return shown;
		},
		more() {
			void press('up', shown + 1);
		},
		less() {
			void press('down', Math.max(0, shown - 1));
		},
		clear() {
			void press('reset', 0);
		}
	};
}
