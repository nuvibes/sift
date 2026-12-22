// SPDX-License-Identifier: AGPL-3.0-or-later
/* Who sees a folder, and what may leave this device from it, as the rows every folder menu draws
 * (Browse, the folder tree and the library rows in `Settings > Folders`, the ground inside a
 * folder), so a folder offers the same verbs in the same words wherever it is right-clicked. */

import type { components } from '$lib/api/schema';
import { menuGroups, type Verb } from '$lib/components/common/verbs';
import type { IconName } from '$lib/design/icons';
import { setKeptLocal } from '$lib/entity/enrichment.svelte';
import { setKeptFromSwaps } from '$lib/components/swap/swap';
import { swapAsk } from '$lib/swap/ask.svelte';
import { askVerb } from '$lib/swap/requests';
import { toasts } from '$lib/shell/toasts.svelte';

interface FolderVerbHandlers {
	/** Hide the folder from this account, or bring it back. Takes what it should become. */
	hide?: (hidden: boolean) => void;
	/** Open the sharing panel on the folder. */
	share?: () => void;
	/** A guest's request for the folder in a swap (`askForFolders`). */
	ask?: () => void;
	/** Put "Don't enrich" on the folder or take it off. Takes what it should become. */
	keepLocal?: (kept: boolean) => void;
	/** Put "Don't swap" on the folder or take it off. Takes what it should become. */
	keepFromSwaps?: (kept: boolean) => void;
}

interface FolderVerbsContext {
	isAdmin: boolean;
	/** Whether the folder is hidden now, so the row offers the way back out. */
	hidden?: boolean;
	/** The library rows say "Edit sharing", for the panel it opens. */
	shareLabel?: string;
	/** The folder's own "Don't enrich" and "Don't swap", so each row offers the way back out. */
	keptLocal?: boolean;
	keptFromSwaps?: boolean;
	handlers: FolderVerbHandlers;
}

/** The folder's who-sees-it rows. Sharing is an admin's, like on every wall. */
export function folderVerbs(context: FolderVerbsContext): Verb[] {
	const {
		isAdmin,
		hidden = false,
		shareLabel = 'Share',
		keptLocal = false,
		keptFromSwaps = false,
		handlers
	} = context;
	const verbs: Verb[] = [];
	const { hide, share, ask, keepLocal, keepFromSwaps } = handlers;
	if (!isAdmin && ask) verbs.push(askVerb(() => ask()));
	if (hide && !hidden) {
		verbs.push({
			id: 'hide',
			label: 'Hide',
			icon: 'visibility_off',
			group: 'share',
			run: () => hide(true)
		});
	}
	if (isAdmin && share) {
		verbs.push({
			id: 'share',
			label: shareLabel,
			icon: 'group',
			filled: true,
			group: 'share',
			run: () => share()
		});
	}
	if (hide && hidden) {
		verbs.push({
			id: 'hide',
			label: 'Unhide',
			icon: 'visibility',
			group: 'share',
			run: () => hide(false)
		});
	}
	/* WHAT MAY LEAVE THIS DEVICE, the entity pages' two rows in their words and glyphs: an
	   admin's, since the mark is read by every pass and every swap, and it reaches every file
	   under the folder. */
	if (isAdmin && keepLocal) {
		verbs.push({
			id: 'keep-local',
			label: keptLocal ? 'Allow enrichment' : "Don't enrich",
			icon: keptLocal ? 'public' : 'shield',
			group: 'enrich',
			run: () => keepLocal(!keptLocal)
		});
	}
	if (isAdmin && keepFromSwaps) {
		verbs.push({
			id: 'keep-from-swaps',
			label: keptFromSwaps ? 'Allow swapping' : "Don't swap",
			icon: keptFromSwaps ? 'swap_horiz' : 'do_not_disturb_on',
			group: 'enrich',
			run: () => keepFromSwaps(!keptFromSwaps)
		});
	}
	return verbs;
}

/** A guest asks for these folders in a swap: every file under each that is shared with them. */
export function askForFolders(folders: readonly { id: string; name: string }[]): void {
	swapAsk.things(folders.map(({ id, name }) => ({ kind: 'folder' as const, id, name })));
}

/** Ask the stash-boxes about everything in the folder, putting exact matches straight on. An
 *  admin's, as every enrich is. */
export function enrichVerb(label: string, run: (ids: string[]) => void): Verb {
	return { id: 'enrich', label, icon: 'auto_fix_high', group: 'enrich', run };
}

/** Read the folder from the disk again, and nothing after it. */
export function scanVerb(
	label: string,
	run: (ids: string[]) => void,
	icon: IconName = 'sync'
): Verb {
	return { id: 'scan', label, icon, group: 'change', run };
}

/** What several picked folders can be told together, each given the picked folders. */
export interface PickedFolderHandlers {
	enrich?: (ids: string[]) => void;
	scan?: (ids: string[]) => void;
	hide?: (ids: string[], hidden: boolean) => void;
	share?: (ids: string[]) => void;
	ask?: (ids: string[]) => void;
	keepLocal?: (ids: string[], kept: boolean) => void;
	keepFromSwaps?: (ids: string[], kept: boolean) => void;
}

interface PickedFoldersContext {
	isAdmin: boolean;
	ids: string[];
	/* Each true only when EVERY picked folder is, the walls' rule for a mixed pick: the press then
	   moves the rest the same way, and a second press undoes the lot. */
	hidden: boolean;
	keptLocal: boolean;
	keptFromSwaps: boolean;
	handlers: PickedFolderHandlers;
}

/** The rows a folder menu draws, over several folders: for the bar, and for the menu of a picked
 *  row. */
export function pickedFolderVerbs(context: PickedFoldersContext): Verb[] {
	const { isAdmin, ids, handlers } = context;
	const { enrich, scan, hide, share, ask, keepLocal, keepFromSwaps } = handlers;
	const verbs: Verb[] = [];
	if (isAdmin && enrich) verbs.push(enrichVerb('Auto-enrich', enrich));
	if (scan) verbs.push(scanVerb('Scan now', scan));
	const each = folderVerbs({
		isAdmin,
		hidden: context.hidden,
		keptLocal: context.keptLocal,
		keptFromSwaps: context.keptFromSwaps,
		handlers: {
			hide: hide && ((hidden) => hide(ids, hidden)),
			share: share && (() => share(ids)),
			ask: ask && (() => ask(ids)),
			keepLocal: keepLocal && ((kept) => keepLocal(ids, kept)),
			keepFromSwaps: keepFromSwaps && ((kept) => keepFromSwaps(ids, kept))
		}
	});
	/* Hide and Share named on the bar, the two anybody picks a run of folders for. */
	return [
		...verbs,
		...each.map((verb) =>
			verb.id === 'hide' || verb.id === 'share' ? { ...verb, primary: true } : verb
		)
	];
}

/** A folder as the marks need it: its own two switches, as the folder list carries them. */
type FolderView = components['schemas']['FolderView'];
type FolderMarked = Pick<FolderView, 'id'> &
	Partial<Pick<FolderView, 'keep_local' | 'keep_from_swaps'>>;

/** The mark a folder row wears (`SharingMark`'s `refused`): Don't enrich first, it keeps back more. */
export function refusedOf(folder: FolderMarked): 'local' | 'swap' | undefined {
	if (folder.keep_local) return 'local';
	return folder.keep_from_swaps ? 'swap' : undefined;
}

/** `folderVerbs` with a folder's two marks, in the parts a menu draws (`menuGroups`). */
export function folderMenuParts(context: FolderVerbsContext, marks?: FolderMarks): Verb[][] {
	if (!marks) return menuGroups(folderVerbs(context));
	return menuGroups(
		folderVerbs({
			...context,
			keptLocal: marks.keptLocal,
			keptFromSwaps: marks.keptFromSwaps,
			handlers: {
				...context.handlers,
				keepLocal: marks.keepLocal,
				keepFromSwaps: marks.keepFromSwaps
			}
		})
	);
}

/** What `folderVerbs` takes for the two marks on one folder. */
export interface FolderMarks {
	keptLocal: boolean;
	keptFromSwaps: boolean;
	keepLocal: (kept: boolean) => void;
	keepFromSwaps: (kept: boolean) => void;
}

/** The two marks on one folder, read off its row and written through the same doors as a person's
 * (`setKeptLocal`, `setKeptFromSwaps`), so every folder menu presses them one way. */
export function folderMarks(folder: FolderMarked, after: () => void): FolderMarks {
	return {
		keptLocal: folder.keep_local === true,
		keptFromSwaps: folder.keep_from_swaps === true,
		keepLocal: (kept) => void setKeptLocal('folder', folder.id, kept).then(after),
		keepFromSwaps: (kept) =>
			void setKeptFromSwaps('folder', folder.id, kept).then(
				() => {
					toasts.show(
						kept
							? "Sift won't offer this folder or the files in it in a swap"
							: 'This folder can be offered in a swap again',
						{ tone: 'success' }
					);
					after();
				},
				() =>
					toasts.show("Sift couldn't change whether this folder can be swapped", { tone: 'error' })
			)
	};
}
