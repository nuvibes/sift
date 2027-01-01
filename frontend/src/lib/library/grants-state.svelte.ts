import { api, ApiError } from '$lib/api/client';
import { bridge } from '$lib/bridge';
import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
import type { components } from '$lib/api/schema';

export type Granted = components['schemas']['GrantView'];

function refusalFrom(error: unknown, fallback: string): string {
	return error instanceof ApiError ? (error.detail ?? error.message) : fallback;
}

export class Grants {
	items = $state<Granted[]>([]);
	loading = $state(true);
	failed = $state<string | null>(null);
	busy = $state(false);

	get canAdd(): boolean {
		return bridge.canChooseFolder();
	}

	follow(): void {
		whenChanged(libraryChanges, () => void this.load());
	}

	async load(): Promise<void> {
		this.loading = true;
		try {
			const body = await api.get<components['schemas']['GrantsView']>('/library/grants');
			this.items = body.grants;
			this.failed = null;
		} catch (error) {
			this.failed = refusalFrom(error, "Sift couldn't load the folders you've added. Try again.");
		} finally {
			this.loading = false;
		}
	}

	async ensure(path: string): Promise<void> {
		try {
			await api.post('/library/grants', { body: { path } });
			await this.load();
		} catch {}
	}
}
