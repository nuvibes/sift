import { api } from '$lib/api/client';
import { DownloadWatch } from '$lib/jobs/watch-download.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { components } from '$lib/api/schema';

export type Ending = Pick<components['schemas']['JobView'], 'state' | 'error' | 'progress'>;

async function rowOf(type: string, jobId: string): Promise<Ending | null> {
	const page = await api.get<components['schemas']['JobsPage']>('/jobs', {
		query: { type, limit: 50 }
	});
	return page.jobs.find((one) => one.id === jobId) ?? null;
}

export function endedWithout(row: Ending | null, what = 'the models'): string {
	if (row?.state === 'failed' && row.error) return row.error.replace(/^[A-Z]\w*:\s*/, '');
	if (row?.state === 'canceled') {
		return row.progress > 0
			? 'Download canceled. If you start it again, it continues from where it stopped.'
			: 'Download canceled.';
	}
	return `The download of ${what} didn't finish. See why in Activity.`;
}

export class ModelFetchWatch extends DownloadWatch {
	#last = '';

	constructor(
		type: string,
		arrived: (row: Ending | null) => Promise<string | null>,
		what?: string
	) {
		super(type, async () => {
			const row = await rowOf(type, this.#last).catch(() => null);
			const usable = await arrived(row);
			const said = usable ?? endedWithout(row, what);
			toasts.show(said, { tone: usable === null ? 'error' : 'success' });
			return said;
		});
	}

	override follow(jobId: string, state = 'queued'): void {
		this.#last = jobId;
		super.follow(jobId, state);
	}
}
