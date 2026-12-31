import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { announceSkipped, inChunks, type BulkWriteDone } from '$lib/library/bulk';
import { libraryChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import {
	place,
	thing,
	type ToastPiece,
	type ToastWords
} from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import { vaultPrompt } from '$lib/shell/vault.svelte';

/* Putting a thing in the vault from a menu, wherever the menu is. */

/** What a folder's write answers: the files that left the folder and stay hidden by themselves. */
export type StillHidden = components['schemas']['FolderVaultWritten'];
/** What hiding several files answers: which of them changed. */
export type FilesHidden = components['schemas']['VaultManyWritten'];
type VaultSource = components['schemas']['VaultSourceResponse'];

/** Hide a folder, or bring it back. */
export function setFolderVault(id: string, vault: boolean): Promise<StillHidden> {
	return api.put<StillHidden>(`/folders/${id}/vault`, { body: { vault } });
}

/** How the caller performs the write for one id. Each kind of thing has its own endpoint. */
type SetVault = (id: string, vault: boolean) => Promise<StillHidden | void>;

/** How the caller performs the write for a WHOLE selection, where its endpoint takes a list. */
type SetVaultMany = (
	ids: string[],
	vault: boolean
) => Promise<BulkWriteDone & Partial<StillHidden> & Partial<Pick<FilesHidden, 'changed_ids'>>>;

/** A write of many as however many requests the server's limit of ids takes, answered as one.
 * It stops at the first request that leaves a file out, which says why. */
export function inParts(send: SetVaultMany): SetVaultMany {
	return async (ids, vault) => {
		const parts = inChunks(ids);
		if (parts.length <= 1) return await send(ids, vault);
		let whole: Awaited<ReturnType<SetVaultMany>> | undefined;
		for (const part of parts) {
			const done = await send(part, vault);
			whole = !whole
				? done
				: {
						...done,
						changed: whole.changed + done.changed,
						still_hidden: (whole.still_hidden ?? 0) + (done.still_hidden ?? 0),
						changed_ids:
							whole.changed_ids && done.changed_ids
								? [...whole.changed_ids, ...done.changed_ids]
								: undefined
					};
			if (done.skipped > 0) break;
		}
		return whole!;
	};
}

interface HideOptions {
	/** What these are, in a sentence: "file", "folder", "person", "collection". */
	noun: string;
	/** Plural of the above, when it is not the obvious one. */
	plural?: string;
	set: SetVault;
	/** The same write for the whole selection in one request, for the kinds whose endpoint takes a
	 *  list. Left out by a kind that has no such endpoint, which is every kind but files. */
	setMany?: SetVaultMany;
	/** Take a row off the screen immediately, before the list is re-read. */
	forget?: (id: string) => void;
	/** Read the list again, for rows taken off at the press that did not go. */
	restore?: () => void;
	/** Whether what was hidden is still on screen afterwards. */
	stays?: boolean;
	/** One of them by its name, as a link, where the caller has the name in hand. */
	named?: (id: string) => ToastPiece | undefined;
}

/** A PIN has to exist before anything can go in, and this is what a refusal looks like. */
export const NO_PIN = [
	'Create a PIN in ',
	place('Profile', '/settings/profile#profile.pin'),
	' first. You need the PIN to see hidden files again.'
];

/* What the PIN prompt says it is for when an Undo raised it: the act waiting on the PIN, rather
   than "Unlock Hidden", which is the prompt's own reason and reads wrong here. */
export const UNDO_HIDING = 'Undo hiding';

/** Hide, or unhide: the same action pointed the other way. */
export async function setHidden(
	ids: string[],
	hide: boolean,
	options: HideOptions
): Promise<string[]> {
	// Asked before the write: the press may take the row that holds the name off the screen.
	const names = new Map(ids.map((id) => [id, options.named?.(id)]));
	const setMany = options.setMany;
	if (setMany) {
		const { sent, still, unchanged } = await inOneRequest(ids, hide, setMany, options);
		if (sent.length > 0) return announce(sent, hide, options, names.get(sent[0]), still, unchanged);
		if (unchanged > 0) toasts.show(neededNoChange(unchanged, options), { tone: 'success' });
		return sent;
	}
	const moved: string[] = [];
	let still = 0;
	for (const id of ids) {
		try {
			still += (await options.set(id, hide))?.still_hidden ?? 0;
			options.forget?.(id);
			moved.push(id);
		} catch (error) {
			refused(error, hide);
			break;
		}
	}
	if (moved.length === 0) return moved;
	return announce(moved, hide, options, names.get(moved[0]), still);
}

/** The whole selection in ONE request, for a kind whose endpoint takes a list. */
async function inOneRequest(
	ids: string[],
	hide: boolean,
	setMany: SetVaultMany,
	options: HideOptions
): Promise<{ sent: string[]; still: number; unchanged: number }> {
	const none = { sent: [], still: 0, unchanged: 0 };
	// Off the screen at the press, as a delete; whatever did not go comes back with a re-read.
	const forget = options.forget;
	if (forget) for (const id of ids) forget(id);
	let done: Awaited<ReturnType<SetVaultMany>>;
	try {
		done = await setMany(ids, hide);
	} catch (error) {
		if (forget) options.restore?.();
		refused(error, hide);
		return none;
	}
	if (done.skipped === 0) {
		const sent = done.changed_ids ?? [...ids];
		const unchanged = ids.length - sent.length;
		// A file that needed no change is where it was, so its row comes back.
		if (forget && unchanged > 0) options.restore?.();
		return { sent, still: done.still_hidden ?? 0, unchanged };
	}
	announceSkipped(done, options.noun);
	// Some of it landed and this cannot say which, so the wall reads itself again.
	if (forget) options.restore?.();
	if (done.changed > 0) libraryChanges.changed();
	return none;
}

/** Said where a folder is unhidden from a panel naming it, which tells nothing else. A library
 * folder is named in words: it has no page of its own to open. */
export function sayStillHidden(
	folder: Pick<VaultSource, 'source_id' | 'source_name' | 'source_type'>,
	answer: Pick<StillHidden, 'still_hidden'> | void
): void {
	if (!answer?.still_hidden || folder.source_id == null) return;
	const name = folder.source_name ?? 'the folder';
	const said = folder.source_type === 'root' ? name : thing('folder', folder.source_id, name);
	toasts.show(['Unhid ', said, ...stillInHidden(answer.still_hidden, name)], { tone: 'success' });
}

/** The files a folder just unhidden leaves in Hidden, and the way to them; `left` names it. */
export function stillInHidden(files: number, left: string): (string | ToastPiece)[] {
	const which = files === 1 ? '1 file' : `${counted(files)} files`;
	const are = files === 1 ? 'is' : 'are';
	return [`. ${which} that left ${left} ${are} still in `, place('Hidden', '/hidden'), '.'];
}

/** "this file", or "3 files". */
function whatOf(count: number, options: HideOptions): string {
	return count === 1
		? `this ${options.noun}`
		: `${counted(count)} ${options.plural ?? `${options.noun}s`}`;
}

/** The rest of a selection, in the words a task's note uses. */
function neededNoChange(count: number, options: HideOptions): string {
	return `${count === 1 ? `1 ${options.noun}` : whatOf(count, options)} needed no change.`;
}

/** Undoing a hide made with the vault shut, when the PIN was asked for and not given. */
function stillHidden(count: number, options: HideOptions): void {
	const what = whatOf(count, options);
	toasts.show(
		`${what.charAt(0).toUpperCase()}${what.slice(1)} stayed hidden, because Hidden is still locked`,
		{ icon: 'lock' }
	);
}

/** Whether a hide was refused for want of a PIN. A selection of everything that is busy or gone is
 * a 409 as well, and says so in the server's words. */
export function wantsAPin(error: unknown): boolean {
	return error instanceof ApiError && (error.status === 401 || error.status === 409) && !error.said;
}

/** The one failure worth its own sentence, and the flat one for everything else. */
function refused(error: unknown, hide: boolean): void {
	toasts.show(
		wantsAPin(error)
			? NO_PIN
			: hide
				? "Sift couldn't hide what you chose"
				: "Sift couldn't unhide what you chose",
		{ tone: 'error', failure: error }
	);
}

/** What went, and the one press back. The same sentence whichever way the write was sent. */
function announce(
	moved: string[],
	hide: boolean,
	options: HideOptions,
	first?: ToastPiece,
	still = 0,
	unchanged = 0
): string[] {
	/* Never by name once Hidden is locked over it: the name is what was just hidden. */
	const shown = !hide || options.stays;
	const one = shown && moved.length === 1 ? first : undefined;
	const [verb, after] = !hide
		? ['Unhid ', '']
		: options.stays
			? ['Hid ', '. Still shown here because Hidden is unlocked.']
			: ['Hid ', '. Unlock Hidden to see what you hid.'];
	const left = one?.text ?? `the ${moved.length === 1 ? 'folder' : 'folders'}`;
	const others = unchanged > 0 ? `. ${neededNoChange(unchanged, options)}` : '';
	const tail = others + (others ? after.slice(1) : after);
	const rest = still > 0 ? stillInHidden(still, left) : tail ? [tail] : [];
	const alone = unchanged > 0 && moved.length === 1 ? `1 ${options.noun}` : undefined;
	const words = [verb, one ?? alone ?? whatOf(moved.length, options), ...rest];
	const done: ToastWords = one || still > 0 ? words : words.join('');
	toasts.show(done, {
		tone: 'success',
		/* One press back. Hiding takes the row off the screen, so there is nothing left to
		 * right-click and nothing saying what went. */
		action: { label: 'Undo', run: () => void undoHidden(moved, hide, options) }
	});
	return moved;
}

/** Put back exactly what the last one moved. Quiet: this is already the way back. */
async function undoHidden(ids: string[], wasHidden: boolean, options: HideOptions): Promise<void> {
	let outcome = await putBack(ids, wasHidden, options);
	if (outcome === 'locked') {
		if (!(await vaultPrompt.opened(UNDO_HIDING))) {
			stillHidden(ids.length, options);
			return;
		}
		outcome = await putBack(ids, wasHidden, options);
	}
	if (outcome === 'failed' || outcome === 'locked') {
		toasts.show("That change couldn't be undone", { tone: 'error' });
		return;
	}
	// However they left, the way back is one re-read of everything: what came back belongs on
	// whatever wall is being looked at, and only the wall can say where.
	if (outcome === 'done') libraryChanges.changed();
}

/** One attempt at the way back, and what came of it. */
async function putBack(
	ids: string[],
	wasHidden: boolean,
	options: HideOptions
): Promise<'done' | 'quiet' | 'locked' | 'failed'> {
	try {
		if (options.setMany) {
			const done = await options.setMany(ids, !wasHidden);
			if (done.skipped > 0) {
				if (wasHidden && done.vault_locked && done.changed === 0) return 'locked';
				announceSkipped(done, options.noun);
				return done.changed === 0 ? 'quiet' : 'done';
			}
		} else {
			for (const id of ids) await options.set(id, !wasHidden);
		}
	} catch (error) {
		const status = error instanceof ApiError ? error.status : 0;
		return wasHidden && status === 404 ? 'locked' : 'failed';
	}
	return 'done';
}
