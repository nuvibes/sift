// SPDX-License-Identifier: AGPL-3.0-or-later
/* A folder's own rows on Browse, declared for the one menu builder every wall uses (`menuGroups`),
 * beside the who-sees-it rows every folder menu shares (`folderVerbs`). */

import type { Verb } from '$lib/components/common/verbs';
import { createSetVerb } from './folder-photo-sets';
import { enrichVerb, scanVerb } from './folder-verbs';

/** Offer the folders in a swap, every file under them, or take them back out of it. */
export function swapVerb(inSwap: boolean, run: () => void): Verb {
	return inSwap
		? { id: 'swap', label: 'Remove from the swap', icon: 'swap_horiz', group: 'share', run }
		: { id: 'swap', label: 'Offer in a swap', icon: 'swap_horiz', group: 'share', run };
}

export interface BrowseFolderHandlers {
	move: () => void;
	relocate: () => void;
	rename: () => void;
	renameFiles: () => void;
	enrich: () => void;
	scan: () => void;
	properties: () => void;
	remove: () => void;
	swap: () => void;
	createSet: () => void;
}

interface BrowseFolderContext {
	isAdmin: boolean;
	/** A folder inside a library folder; a library folder itself is the Folders screen's to change. */
	inside: boolean;
	/** Already among the swap's picks. */
	inSwap: boolean;
	handlers: BrowseFolderHandlers;
}

/** What one folder on Browse offers besides who sees it: Properties for everybody, the rest an
 *  admin's, and nothing that writes to a library folder itself. */
export function browseFolderVerbs({
	isAdmin,
	inside,
	inSwap,
	handlers
}: BrowseFolderContext): Verb[] {
	const verbs: Verb[] = [
		{ id: 'properties', label: 'Properties', icon: 'info', group: 'file', run: handlers.properties }
	];
	if (!isAdmin) return verbs;
	verbs.push(
		createSetVerb(handlers.createSet),
		enrichVerb('Auto-enrich this folder', handlers.enrich),
		scanVerb('Scan this folder', handlers.scan),
		swapVerb(inSwap, handlers.swap)
	);
	if (!inside) return verbs;
	verbs.push(
		{
			id: 'move',
			label: 'Move to\u2026',
			icon: 'drive_file_move',
			group: 'change',
			run: handlers.move
		},
		{
			id: 'relocate',
			label: 'Change location\u2026',
			icon: 'drive_file_move',
			group: 'change',
			run: handlers.relocate
		},
		{ id: 'rename', label: 'Rename', icon: 'edit_square', group: 'change', run: handlers.rename },
		{
			id: 'rename-files',
			label: 'Rename files in this folder',
			icon: 'edit_square',
			group: 'change',
			run: handlers.renameFiles
		},
		{
			id: 'delete',
			label: 'Delete',
			icon: 'delete',
			destructive: true,
			run: handlers.remove
		}
	);
	return verbs;
}
