import { api, ApiError } from '$lib/api/client';
import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { forgetEnrichBoxes } from '$lib/entity/enrichment.svelte';
import type { components } from '$lib/api/schema';

export type StashBox = components['schemas']['BoxResponse'];

export type FoundRecord = components['schemas']['RecordFound'];

export type BoxAnswer = components['schemas']['BoxAnswer'];

export const STASH_SCAN_KEY = 'stash_boxes.scan';

export const KNOWN_BOXES = [
	{ name: 'StashDB', endpoint: 'https://stashdb.org/graphql' },
	{ name: 'FansDB', endpoint: 'https://fansdb.cc/graphql' },
	{ name: 'PMVStash', endpoint: 'https://pmvstash.org/graphql' }
] as const;

function said(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return UNREACHABLE;
}

export class StashBoxes {
	#items = $state<StashBox[]>([]);
	#problem = $state<string | null>(null);
	#busy = $state(false);

	get items(): StashBox[] {
		return this.#items;
	}

	get problem(): string | null {
		return this.#problem;
	}

	get busy(): boolean {
		return this.#busy;
	}

	follow(): void {
		whenChanged(settingChanges, () => void this.load());
	}

	async load(): Promise<void> {
		forgetEnrichBoxes();
		try {
			const answer = await api.get<components['schemas']['BoxList']>('/stash-boxes');
			this.#items = answer.boxes;
			this.#problem = null;
		} catch (error) {
			this.#problem = said(error);
			this.#items = [];
		}
	}

	async add(box: {
		name: string;
		endpoint: string;
		api_key: string | null;
	}): Promise<string | undefined> {
		this.#busy = true;
		try {
			await api.post('/stash-boxes', { body: box });
			await this.load();
			return undefined;
		} catch (error) {
			return said(error);
		} finally {
			this.#busy = false;
		}
	}

	async setEnabled(id: string, enabled: boolean): Promise<string | undefined> {
		return this.#write(id, { enabled });
	}

	async setPace(id: string, requests_per_minute: number): Promise<string | undefined> {
		return this.#write(id, { requests_per_minute });
	}

	async setRoute(id: string, route: string | null): Promise<string | undefined> {
		return this.#write(id, { route });
	}

	async replaceKey(id: string, api_key: string): Promise<string | undefined> {
		try {
			await api.put(`/stash-boxes/${id}/key`, { body: { api_key } });
			await this.load();
			return undefined;
		} catch (error) {
			return said(error);
		}
	}

	async forget(id: string): Promise<string | undefined> {
		try {
			await api.del(`/stash-boxes/${id}`);
			await this.load();
			return undefined;
		} catch (error) {
			return said(error);
		}
	}

	async forgetAnswers(id: string): Promise<string | undefined> {
		try {
			await api.del(`/stash-boxes/${id}/answers`);
			return undefined;
		} catch (error) {
			return said(error);
		}
	}

	async check(id: string): Promise<string | undefined> {
		try {
			const answer = await api.post<components['schemas']['CheckResult']>(
				`/stash-boxes/${id}/check`
			);
			return answer.ok ? undefined : (answer.problem ?? "The stash-box didn't respond.");
		} catch (error) {
			return said(error);
		}
	}

	async lookUp(term: string): Promise<BoxAnswer[]> {
		const answer = await api.get<components['schemas']['LookUpResult']>('/stash-boxes/look-up', {
			query: { term }
		});
		return answer.answers;
	}

	async recognise(assetId: string): Promise<BoxAnswer[]> {
		const answer = await api.get<components['schemas']['LookUpResult']>(
			`/stash-boxes/recognise/${assetId}`
		);
		return answer.answers;
	}

	async #write(id: string, body: Record<string, unknown>): Promise<string | undefined> {
		try {
			await api.put(`/stash-boxes/${id}`, { body });
			await this.load();
			return undefined;
		} catch (error) {
			return said(error);
		}
	}
}
