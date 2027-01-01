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

export type StillHidden = components['schemas']['FolderVaultWritten'];
export type FilesHidden = components['schemas']['VaultManyWritten'];
type VaultSource = components['schemas']['VaultSourceResponse'];

export function setFolderVault(id: string, vault: boolean): Promise<StillHidden> {
	return api.put<StillHidden>(`/folders/${id}/vault`, { body: { vault } });
}

type SetVault = (id: string, vault: boolean) => Promise<StillHidden | void>;

type SetVaultMany = (
	ids: string[],
	vault: boolean
) => Promise<BulkWriteDone & Partial<StillHidden> & Partial<Pick<FilesHidden, 'changed_ids'>>>;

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
	noun: string;
	plural?: string;
	set: SetVault;
	setMany?: SetVaultMany;
	forget?: (id: string) => void;
	restore?: () => void;
	stays?: boolean;
	named?: (id: string) => ToastPiece | undefined;
}

export const NO_PIN = [
	'Create a PIN in ',
	place('Profile', '/settings/profile#profile.pin'),
	' first. You need it to see your hidden files again.'
];

export const UNDO_HIDING = 'Undo hiding';

export async function setHidden(
	ids: string[],
	hide: boolean,
	options: HideOptions
): Promise<string[]> {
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

async function inOneRequest(
	ids: string[],
	hide: boolean,
	setMany: SetVaultMany,
	options: HideOptions
): Promise<{ sent: string[]; still: number; unchanged: number }> {
	const none = { sent: [], still: 0, unchanged: 0 };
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
		if (forget && unchanged > 0) options.restore?.();
		return { sent, still: done.still_hidden ?? 0, unchanged };
	}
	announceSkipped(done, options.noun);
	if (forget) options.restore?.();
	if (done.changed > 0) libraryChanges.changed();
	return none;
}

export function sayStillHidden(
	folder: Pick<VaultSource, 'source_id' | 'source_name' | 'source_type'>,
	answer: Pick<StillHidden, 'still_hidden'> | void
): void {
	if (!answer?.still_hidden || folder.source_id == null) return;
	const name = folder.source_name ?? 'the folder';
	const said = folder.source_type === 'root' ? name : thing('folder', folder.source_id, name);
	toasts.show(['Unhid ', said, ...stillInHidden(answer.still_hidden, name)], { tone: 'success' });
}

export function stillInHidden(files: number, left: string): (string | ToastPiece)[] {
	const which = files === 1 ? '1 file' : `${counted(files)} files`;
	const are = files === 1 ? 'is' : 'are';
	return [`. ${which} that left ${left} ${are} still in `, place('Hidden', '/hidden'), '.'];
}

function whatOf(count: number, options: HideOptions): string {
	return count === 1
		? `this ${options.noun}`
		: `${counted(count)} ${options.plural ?? `${options.noun}s`}`;
}

function neededNoChange(count: number, options: HideOptions): string {
	return `${count === 1 ? `1 ${options.noun}` : whatOf(count, options)} needed no change.`;
}

function stillHidden(count: number, options: HideOptions): void {
	const what = whatOf(count, options);
	toasts.show(
		`${what.charAt(0).toUpperCase()}${what.slice(1)} stayed hidden, because Hidden is locked`,
		{ icon: 'lock' }
	);
}

export function wantsAPin(error: unknown): boolean {
	return error instanceof ApiError && (error.status === 401 || error.status === 409) && !error.said;
}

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

function announce(
	moved: string[],
	hide: boolean,
	options: HideOptions,
	first?: ToastPiece,
	still = 0,
	unchanged = 0
): string[] {
	const shown = !hide || options.stays;
	const one = shown && moved.length === 1 ? first : undefined;
	const [verb, after] = !hide
		? ['Unhid ', '']
		: options.stays
			? ['Hid ', '. They still show because Hidden is unlocked.']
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
		action: { label: 'Undo', run: () => void undoHidden(moved, hide, options) }
	});
	return moved;
}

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
		toasts.show("Sift couldn't undo that change", { tone: 'error' });
		return;
	}
	if (outcome === 'done') libraryChanges.changed();
}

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
