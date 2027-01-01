import { api, ApiError } from '$lib/api/client';
import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
import { accelWatch } from '$lib/jobs/accelerator.svelte';
import type { components } from '$lib/api/schema';
import { COPY } from './GraphicsCard.search';

type Accelerator = components['schemas']['AcceleratorView'];

const TEST_LIMIT_MS = 150_000;

export class GraphicsCardState {
	accel = $state<Accelerator | null>(null);
	testing = $state(false);
	tested = $state<{ works: boolean; problem: string | null } | null>(null);
	removing = $state(false);

	readonly removable = $derived(this.accel?.installed === true && !accelWatch.running);

	follow(): void {
		whenChanged(settingChanges, () => void this.read());
	}

	async read(): Promise<void> {
		try {
			this.accel = await api.get<Accelerator>('/performance/accelerator');
		} catch {
			this.accel = null;
		}
	}

	async reread(): Promise<void> {
		const drawn = this.accel;
		const read = await api.get<Accelerator>('/performance/accelerator');
		if (this.accel === drawn) this.accel = read;
	}

	async install(): Promise<void> {
		this.tested = null;
		try {
			const started = await api.post<Accelerator>('/performance/accelerator');
			this.accel = started;
			if (started.job_id) accelWatch.follow(started.job_id);
		} catch (error) {
			accelWatch.couldNotStart(
				error instanceof ApiError && error.detail ? error.detail : COPY.install.cannotStart
			);
		}
	}

	async test(): Promise<void> {
		this.testing = true;
		try {
			this.tested = await api.post<components['schemas']['AcceleratorTestView']>(
				'/performance/accelerator/test',
				{ signal: AbortSignal.timeout(TEST_LIMIT_MS) }
			);
		} catch (error) {
			this.tested = {
				works: false,
				problem:
					error instanceof DOMException && error.name === 'TimeoutError'
						? COPY.test.noAnswer
						: error instanceof ApiError && error.detail
							? error.detail
							: COPY.test.failed
			};
		} finally {
			this.testing = false;
		}
	}

	async remove(): Promise<void> {
		this.removing = true;
		this.tested = null;
		try {
			this.accel = await api.del<Accelerator>('/performance/accelerator');
		} finally {
			this.removing = false;
		}
	}
}
