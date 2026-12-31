/* LIVE: followed by lib/components/organize/ExtraCopiesBar.svelte (re-read on libraryChanges) */
/* Removing extra copies by themselves, as the exact duplicates panel draws it: the setting, the
 * count a confirm names before it is turned on, and what the last pass did and left. */
import { api, ApiError } from '$lib/api/client';
import { readTo } from '$lib/api/read-to';
import type { components } from '$lib/api/schema';
import { counted } from '$lib/entity/entity-counts';
import { formatBytes } from '$lib/settings-ui/maintenance-state.svelte';

export type ExtraCopiesView = components['schemas']['ExtraCopiesView'];
export type ExtraCopiesCount = components['schemas']['ExtraCopiesCount'];
export type Mode = ExtraCopiesView['mode'];
type LeftCopy = components['schemas']['LeftCopyView'];

/* Why a copy stayed, said after its count. */
const STAYED: Record<string, string> = {
	read_only: 'in a read-only folder',
	storage_unknown: "on a disk Sift couldn't identify",
	shared_differently: 'with different sharing from the copy you keep',
	photo_set: 'in the folder of a Photo Set',
	kept_unreadable: "because Sift couldn't open the copy to keep",
	changed: 'changed after the last scan',
	in_use: 'in use by another app',
	linked: 'in a folder linked from somewhere else',
	refused: 'blocked by the disk'
};

export function stayedFor(reason: string): string {
	return STAYED[reason] ?? 'left for another reason';
}

function copies(n: number): string {
	return `${counted(n)} ${n === 1 ? 'copy' : 'copies'}`;
}

function files(n: number): string {
	return `${counted(n)} ${n === 1 ? 'file' : 'files'}`;
}

/** The confirm's title, by the mode being turned on. */
export function askTitle(mode: Mode): string {
	return mode === 'disk' ? 'Delete extra copies from disk?' : 'Remove extra copies from Sift?';
}

/** The confirm's two sentences: what goes now and later, and whether it can come back. */
export function askConsequence(mode: Mode, count: ExtraCopiesCount): string {
	const later =
		mode === 'disk'
			? "Deleted copies don't go to the Recycle Bin, so you can't restore them."
			: 'The copies stay on your disk, and you can undo this in History.';
	if (count.copies === 0) {
		return mode === 'disk'
			? `This doesn't delete anything now, but Sift will delete any extra copies it finds later from your disk. ${later}`
			: `This doesn't remove anything now, but Sift will remove any extra copies it finds later. ${later}`;
	}
	const one = count.copies === 1;
	const what = `${copies(count.copies)} of ${files(count.files)}`;
	return mode === 'disk'
		? `${what} ${one ? 'is' : 'are'} deleted from your disk now, which frees up ${formatBytes(count.size_bytes)}. Sift also deletes extra copies it finds later. ${later}`
		: `${what} ${one ? 'is' : 'are'} removed from Sift now. Sift also removes extra copies it finds later. ${later}`;
}

/** Folded under the confirm: which copy stays, and that every copy is checked first. */
export function askMore(mode: Mode): string {
	const read =
		mode === 'disk'
			? " Sift fully compares both copies first, and keeps them if they're different."
			: '';
	return `Sift keeps the oldest copy, and any copy that's the only one on its disk or network share. It checks each copy again before removing it, so it may keep a few.${read}`;
}

export function askLabel(mode: Mode): string {
	return mode === 'disk' ? 'Delete from disk' : 'Remove from Sift';
}

/** What the last pass did, in one sentence, and why any copy stayed. */
export function lastPassSaid(view: ExtraCopiesView): string {
	const last = view.last;
	if (!last) return '';
	const done =
		last.removed === 0
			? "The last task didn't remove any copies"
			: `The last task ${last.mode === 'disk' ? `deleted ${copies(last.removed)} of ${files(last.files)} from your disk, freeing ${formatBytes(last.freed_bytes)}` : `removed ${copies(last.removed)} of ${files(last.files)} from Sift`}`;
	const stayed = last.left.reduce((sum, one) => sum + one.count, 0);
	if (stayed === 0) return `${done}.`;
	const why = last.left.map((one) => `${counted(one.count)} ${stayedFor(one.reason)}`).join(', ');
	return `${done}, and ${copies(stayed)} stayed: ${why}.`;
}

function refusalOf(error: unknown, otherwise: string): string {
	return error instanceof ApiError && error.detail ? error.detail : otherwise;
}

/** The fewest copies one read asks for. */
const LEFT_A_PAGE = 20;

export class ExtraCopies {
	view = $state<ExtraCopiesView | null>(null);
	left = $state<LeftCopy[]>([]);
	busy = $state(false);
	problem = $state<string | undefined>(undefined);

	/** What it does now, and the copies left as far as the list was read before. */
	load(): Promise<void> {
		return this.#read(this.left.length, "Sift couldn't load the extra copies settings.");
	}

	/** The first `wanted` copies left, for a list opened further. */
	more(wanted: number): Promise<void> {
		return this.#read(wanted, "Sift couldn't load the list of copies it kept.");
	}

	async #read(wanted: number, otherwise: string): Promise<void> {
		try {
			const { items, view } = await readTo(
				async (offset, limit) => {
					const view = await api.get<ExtraCopiesView>('/reclaim/automatic', {
						query: { offset, limit }
					});
					return { items: view.left, total: view.left_total, view };
				},
				(one) => one.location_id,
				Math.max(LEFT_A_PAGE, wanted)
			);
			this.view = view;
			this.left = items;
			this.problem = undefined;
		} catch (error) {
			this.problem = refusalOf(error, otherwise);
		}
	}

	/** Added up a page at a time, so no one ask holds the server long. */
	async count(): Promise<ExtraCopiesCount | null> {
		this.busy = true;
		try {
			const total: ExtraCopiesCount = { copies: 0, files: 0, size_bytes: 0, after: null };
			let after = '';
			for (;;) {
				const page = await api.get<ExtraCopiesCount>('/reclaim/automatic/count', {
					query: { after }
				});
				total.copies += page.copies;
				total.files += page.files;
				total.size_bytes += page.size_bytes;
				if (!page.after) return total;
				after = page.after;
			}
		} catch (error) {
			this.problem = refusalOf(error, "Sift couldn't count the extra copies.");
			return null;
		} finally {
			this.busy = false;
		}
	}

	async choose(mode: Mode): Promise<boolean> {
		this.busy = true;
		try {
			await api.post('/reclaim/automatic', { body: { mode } });
			await this.load();
			return true;
		} catch (error) {
			this.problem = refusalOf(error, "Sift couldn't change that setting. Try again.");
			return false;
		} finally {
			this.busy = false;
		}
	}
}
