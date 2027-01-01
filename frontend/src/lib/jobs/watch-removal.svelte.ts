import { DownloadWatch, jobProgress } from '$lib/jobs/watch-download.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

export class RemovalWatch extends DownloadWatch {
	#last: string | null = null;
	succeeded = $state<boolean | null>(null);
	readonly #failed: string;

	constructor(type: string, done: string, failed: string) {
		super(
			type,
			async () => {
				const job = this.#last ? await jobProgress(type, this.#last).catch(() => null) : null;
				this.succeeded = job === null || job.state === 'done';
				const said = this.succeeded ? done : failed;
				toasts.show(said, { tone: this.succeeded ? 'success' : 'error' });
				return said;
			},
			"Sift couldn't show the deletion's progress here. Open Activity to follow the deletion."
		);
		this.#failed = failed;
	}

	override follow(jobId: string, state = 'queued'): void {
		this.#last = jobId;
		this.succeeded = null;
		super.follow(jobId, state);
	}

	override couldNotStart(why = this.#failed): void {
		this.succeeded = false;
		super.couldNotStart(why);
		toasts.show(why, { tone: 'error' });
	}
}

export const faceRemoval = new RemovalWatch(
	'face_forget',
	'Face data deleted',
	"Sift couldn't delete face data"
);

export const indexRemoval = new RemovalWatch(
	'semantic_forget',
	'Smart Search index deleted',
	"Sift couldn't delete the Smart Search index"
);
