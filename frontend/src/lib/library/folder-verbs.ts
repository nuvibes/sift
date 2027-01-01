// SPDX-License-Identifier: AGPL-3.0-or-later

import type { components } from '$lib/api/schema';
import { menuGroups, type Verb } from '$lib/components/common/verbs';
import type { IconName } from '$lib/design/icons';
import { setKeptLocal } from '$lib/entity/enrichment.svelte';
import { setKeptFromSwaps } from '$lib/components/swap/swap';
import { swapAsk } from '$lib/swap/ask.svelte';
import { askVerb } from '$lib/swap/requests';
import { toasts } from '$lib/shell/toasts.svelte';

interface FolderVerbHandlers {
	hide?: (hidden: boolean) => void;
	share?: () => void;
	ask?: () => void;
	keepLocal?: (kept: boolean) => void;
	keepFromSwaps?: (kept: boolean) => void;
}

interface FolderVerbsContext {
	isAdmin: boolean;
	hidden?: boolean;
	shareLabel?: string;
	keptLocal?: boolean;
	keptFromSwaps?: boolean;
	handlers: FolderVerbHandlers;
}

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

export function askForFolders(folders: readonly { id: string; name: string }[]): void {
	swapAsk.things(folders.map(({ id, name }) => ({ kind: 'folder' as const, id, name })));
}

export function enrichVerb(label: string, run: (ids: string[]) => void): Verb {
	return { id: 'enrich', label, icon: 'auto_fix_high', group: 'enrich', run };
}

export function scanVerb(
	label: string,
	run: (ids: string[]) => void,
	icon: IconName = 'sync'
): Verb {
	return { id: 'scan', label, icon, group: 'change', run };
}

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
	hidden: boolean;
	keptLocal: boolean;
	keptFromSwaps: boolean;
	handlers: PickedFolderHandlers;
}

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
	return [
		...verbs,
		...each.map((verb) =>
			verb.id === 'hide' || verb.id === 'share' ? { ...verb, primary: true } : verb
		)
	];
}

type FolderView = components['schemas']['FolderView'];
type FolderMarked = Pick<FolderView, 'id'> &
	Partial<Pick<FolderView, 'keep_local' | 'keep_from_swaps'>>;

export function refusedOf(folder: FolderMarked): 'local' | 'swap' | undefined {
	if (folder.keep_local) return 'local';
	return folder.keep_from_swaps ? 'swap' : undefined;
}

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

export interface FolderMarks {
	keptLocal: boolean;
	keptFromSwaps: boolean;
	keepLocal: (kept: boolean) => void;
	keepFromSwaps: (kept: boolean) => void;
}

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
							? "You can't add this folder or its files to a Swap"
							: 'You can add this folder to a Swap again',
						{ tone: 'success' }
					);
					after();
				},
				() => toasts.show("Sift couldn't change the Swap setting", { tone: 'error' })
			)
	};
}
