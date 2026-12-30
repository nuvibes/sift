import { ApiError } from '$lib/api/client';
import { announceSkipped, type BulkWriteDone } from '$lib/library/bulk';
import { libraryChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { place, type ToastPiece, type ToastWords } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import { vaultPrompt } from '$lib/shell/vault.svelte';

/* Putting a thing in the vault from a menu, wherever the menu is. */

/** How the caller performs the write for one id. Each kind of thing has its own endpoint. */
type SetVault = (id: string, vault: boolean) => Promise<void>;

/** How the caller performs the write for a WHOLE selection, where its endpoint takes a list. */
type SetVaultMany = (ids: string[], vault: boolean) => Promise<BulkWriteDone>;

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
	const first = ids.length > 0 ? options.named?.(ids[0]) : undefined;
	const setMany = options.setMany;
	if (setMany) {
		const sent = await inOneRequest(ids, hide, setMany, options);
		return sent.length === 0 ? sent : announce(sent, hide, options, first);
	}
	const moved: string[] = [];
	for (const id of ids) {
		try {
			await options.set(id, hide);
			options.forget?.(id);
			moved.push(id);
		} catch (error) {
			refused(error, hide);
			break;
		}
	}
	if (moved.length === 0) return moved;
	return announce(moved, hide, options, first);
}

/** The whole selection in ONE request, for a kind whose endpoint takes a list. */
async function inOneRequest(
	ids: string[],
	hide: boolean,
	setMany: SetVaultMany,
	options: HideOptions
): Promise<string[]> {
	// Off the screen at the press, as a delete; whatever did not go comes back with a re-read.
	const forget = options.forget;
	if (forget) for (const id of ids) forget(id);
	let done: BulkWriteDone;
	try {
		done = await setMany(ids, hide);
	} catch (error) {
		if (forget) options.restore?.();
		refused(error, hide);
		return [];
	}
	if (done.skipped === 0) return [...ids];
	announceSkipped(done, options.noun);
	// Some of it landed and this cannot say which, so the wall reads itself again.
	if (forget) options.restore?.();
	if (done.changed > 0) libraryChanges.changed();
	return [];
}

/** "this file", or "3 files". */
function whatOf(count: number, options: HideOptions): string {
	return count === 1
		? `this ${options.noun}`
		: `${counted(count)} ${options.plural ?? `${options.noun}s`}`;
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
	first?: ToastPiece
): string[] {
	/* Never by name once Hidden is locked over it: the name is what was just hidden. */
	const shown = !hide || options.stays;
	const one = shown && moved.length === 1 ? first : undefined;
	const [verb, after] = !hide
		? ['Unhid ', '']
		: options.stays
			? ['Hid ', '. Still shown here because Hidden is unlocked.']
			: ['Hid ', '. Unlock Hidden to see what you hid.'];
	const done: ToastWords = one
		? [verb, one, ...(after ? [after] : [])]
		: `${verb}${whatOf(moved.length, options)}${after}`;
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
