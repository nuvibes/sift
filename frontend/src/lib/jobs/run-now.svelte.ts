import { ApiError, api } from '$lib/api/client';
import { filesSaid } from '$lib/entity/entity-counts';
import { MOST_SELECTED } from '$lib/grid/grid.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { components } from '$lib/api/schema';

/* LIVE: nothing moves it (the passes a file can be run through are the server's code, and a new version reloads the window) */

export type RunNowGroup = components['schemas']['RunNowGroup'];
type RunNowPasses = components['schemas']['RunNowPasses'];
type RunNowStarted = components['schemas']['RunNowStarted'];

let known = $state<RunNowGroup[] | null>(null);
let asking: Promise<void> | null = null;

export function runNowGroups(): readonly RunNowGroup[] {
	return known ?? [];
}

export function loadRunNowGroups(): void {
	if (known !== null || asking !== null) return;
	asking = (async () => {
		try {
			known = (await api.get<RunNowPasses>('/importing/run-now')).groups;
		} catch {
			known = [];
		} finally {
			asking = null;
		}
	})();
}

export async function runNow(ids: string[], run: string): Promise<boolean> {
	if (ids.length > MOST_SELECTED) {
		toasts.show(`Select ${filesSaid(MOST_SELECTED)} or fewer to run a task on them`);
		return false;
	}
	try {
		const started = await api.post<RunNowStarted>('/assets/run', {
			body: { run, asset_ids: ids }
		});
		toasts.show(started.said);
		return true;
	} catch (error) {
		const said = error instanceof ApiError && error.status === 409 ? error.detail : undefined;
		toasts.show(said ?? "Sift couldn't start the task for these files", {
			tone: 'error',
			failure: error
		});
		return false;
	}
}
