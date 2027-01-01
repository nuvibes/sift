import { api } from '$lib/api/client';
import type { InsightsPage, Place } from '$lib/components/insights/period';
import { clock } from '$lib/shell/clock.svelte';

/* LIVE: followed by routes/insights/+page.svelte (the period's answer, on libraryChanges and assetState, through reread) */
export class PeriodAnswer {
	answer = $state<InsightsPage | null>(null);
	arrival = $state(0);
	failed = $state(false);
	failure = $state<unknown>(null);
	loading = $state(true);

	#place: () => Place;
	#rereading = false;
	#owed = false;

	constructor(place: () => Place) {
		this.#place = place;
		$effect(() => {
			const { period, at } = this.#place();
			void clock.hours;
			let current = true;
			this.loading = true;
			this.failed = false;
			api
				.get<InsightsPage>('/insights', { query: { period, at: at ?? undefined } })
				.then((found) => {
					if (!current) return;
					this.answer = found;
					this.arrival += 1;
					this.loading = false;
				})
				.catch((error: unknown) => {
					if (!current) return;
					[this.failed, this.failure] = [true, error];
					this.loading = false;
				});
			return () => {
				current = false;
			};
		});
	}

	reread = async (): Promise<void> => {
		if (this.#rereading) {
			this.#owed = true;
			return;
		}
		this.#rereading = true;
		const { period, at } = this.#place();
		try {
			const found = await api.get<InsightsPage>('/insights', {
				query: { period, at: at ?? undefined }
			});
			const now = this.#place();
			if (this.loading || period !== now.period || at !== now.at) return;
			if (JSON.stringify(found) !== JSON.stringify(this.answer)) this.answer = found;
		} catch {
		} finally {
			this.#rereading = false;
			if (this.#owed) {
				this.#owed = false;
				void this.reread();
			}
		}
	};
}
