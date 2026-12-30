// SPDX-License-Identifier: AGPL-3.0-or-later
/* Several folders told one thing together, from `Settings > Folders`: which of them a press really
 * has to reach, one write per folder a few at a time (no route takes a list of folders), and one
 * sentence for the whole press, saying how many went and which did not. */

import { api, ApiError } from '$lib/api/client';
import { faultIn } from '$lib/api/fault';
import type { BulkWriteDone } from '$lib/library/bulk';
import { stillInHidden, type StillHidden } from '$lib/library/hiding';
import { setKeptFromSwaps } from '$lib/components/swap/swap';
import type { Selection } from '$lib/components/common/selection.svelte';
import { counted } from '$lib/entity/entity-counts';
import { thing, wordsOf, type ToastPiece } from '$lib/components/common/toast-pieces';
import { toasts } from '$lib/shell/toasts.svelte';

/** How many writes go out together: enough to be quick, few enough not to crowd the server. */
export const AT_ONCE = 4;

/** The folder holding this one, or nothing for a library folder's own top. */
type ParentOf = (id: string) => string | null | undefined;

/** Every folder above this one, nearest first. */
function above(id: string, parentOf: ParentOf): string[] {
	const out: string[] = [];
	for (let up = parentOf(id); up && !out.includes(up); up = parentOf(up)) out.push(up);
	return out;
}

/** The picked folders that no other picked folder holds. A scan or an ask reaches everything
 *  inside a folder, so a subfolder picked with its parent would otherwise be done twice. */
export function uncovered(ids: readonly string[], parentOf: ParentOf): string[] {
	const picked = new Set(ids);
	return ids.filter((id) => !above(id, parentOf).some((up) => picked.has(up)));
}

/** Deepest first when hiding, so a subfolder is written while it is still in reach; the folder
 *  holding it first when bringing them back, for the same reason. */
export function hidingOrder(ids: readonly string[], parentOf: ParentOf, hide: boolean): string[] {
	const depth = new Map(ids.map((id) => [id, above(id, parentOf).length]));
	const sign = hide ? -1 : 1;
	return [...ids].sort((one, other) => sign * ((depth.get(one) ?? 0) - (depth.get(other) ?? 0)));
}

/** What one press over several folders came to. */
export interface Settled {
	done: string[];
	failed: string[];
	/** The first refusal: its reference, or the server's own words when nothing went. */
	first?: unknown;
}

/** One write per folder, `atOnce` together, every outcome kept rather than stopping at the first. */
export async function eachFolder(
	ids: readonly string[],
	write: (id: string) => Promise<unknown>,
	atOnce = AT_ONCE
): Promise<Settled> {
	const settled: Settled = { done: [], failed: [] };
	for (let start = 0; start < ids.length; start += atOnce) {
		const batch = ids.slice(start, start + atOnce);
		const results = await Promise.allSettled(batch.map((id) => write(id)));
		results.forEach((result, at) => {
			if (result.status === 'fulfilled') {
				settled.done.push(batch[at]);
				return;
			}
			settled.failed.push(batch[at]);
			settled.first ??= result.reason;
		});
	}
	return settled;
}

/** "Music", "Music and Films", "Music, Films and 3 more": the folders a sentence names. */
export function namesOf(ids: readonly string[], nameOf: (id: string) => string): string {
	const names = ids.slice(0, 3).map(nameOf);
	const more = ids.length - names.length;
	if (more > 0) return `${names.join(', ')} and ${counted(more)} more`;
	if (names.length < 2) return names[0] ?? '';
	return `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
}

/** "1 folder", "3 folders". */
export function foldersSaid(count: number): string {
	return `${counted(count)} ${count === 1 ? 'folder' : 'folders'}`;
}

/** The names `namesOf` says, each a link to its folder. */
export function linksOf(
	ids: readonly string[],
	nameOf: (id: string) => string
): (string | ToastPiece)[] {
	const more = ids.length - 3;
	const named = ids.slice(0, 3).map((id) => thing('folder', id, nameOf(id)));
	return named
		.flatMap((one, at) => {
			if (at === 0) return [one];
			return [at === named.length - 1 && more <= 0 ? ' and ' : ', ', one];
		})
		.concat(more > 0 ? [` and ${counted(more)} more`] : []);
}

/** What a press says: what went, in words around their names, and what a folder that did not go
 *  could not be ("scanned", "changed"). */
type Words = (string | ToastPiece)[];

interface Said {
	went: (folders: Words) => Words;
	not: string;
}

/** The one toast a press over several folders earns, whatever came of it. */
function tellOnce(settled: Settled, said: Said, nameOf: (id: string) => string): void {
	const { done, failed } = settled;
	const went = said.went(linksOf(done, nameOf));
	if (failed.length === 0) {
		toasts.show(went, { tone: 'success' });
		return;
	}
	const missed: Words = [...linksOf(failed, nameOf), ` couldn't be ${said.not}`];
	if (done.length === 0) {
		const { first } = settled;
		// A fault's own sentence is not said again: its reference follows the names.
		const why = first instanceof ApiError && !faultIn(first) ? first.detail : null;
		toasts.show(why ? [...missed, `. ${why}`] : missed, {
			tone: 'error',
			partFailure: first
		});
		return;
	}
	toasts.show([...went, '. ', ...missed, '.'], { tone: 'info', partFailure: settled.first });
}

/** Where a picked folder is: its library folder, and whether it is that library folder's top. */
interface FolderPlace {
	rootId: string;
	top: boolean;
}

/** What the presses need to know about the folders on screen. */
export interface PickedAt {
	parentOf: ParentOf;
	nameOf: (id: string) => string;
	placeOf: (id: string) => FolderPlace | undefined;
}

/** Read the picked folders again, and nothing after it: the Scan every folder row means. A
 *  subfolder picked with the folder holding it is read once, by that folder's scan. */
export async function scanFolders(ids: readonly string[], at: PickedAt): Promise<Settled> {
	const reached = uncovered(ids, at.parentOf);
	const settled = await eachFolder(reached, (id) => {
		const place = at.placeOf(id);
		if (!place) return Promise.reject(new Error('not a folder on this screen'));
		const query = place.top ? { scan_only: true } : { folder_id: id, scan_only: true };
		return api.post(`/library/roots/${place.rootId}/rescan`, { query });
	});
	tellOnce(
		settled,
		{ went: (folders) => ['Checking ', ...folders, ' for new files'], not: 'scanned' },
		at.nameOf
	);
	return settled;
}

/** Ask the stash-boxes about everything in the picked folders, putting exact matches straight
 *  on: Auto-enrich. Once per file, as with the scan. */
export async function enrichFolders(ids: readonly string[], at: PickedAt): Promise<Settled> {
	const reached = uncovered(ids, at.parentOf);
	const settled = await eachFolder(reached, (folder) =>
		api.post('/stash-boxes/scan', { body: { folder, auto: true } })
	);
	tellOnce(
		settled,
		{
			went: (folders) => ['Asking the stash-boxes about the files in ', ...folders],
			not: 'asked about'
		},
		at.nameOf
	);
	return settled;
}

/** "Don't enrich" on every picked folder, or off. A subfolder keeps its own mark, so every
 *  picked folder is written, the parent's covering it or not. */
export async function keepFoldersLocal(
	ids: readonly string[],
	kept: boolean,
	at: PickedAt
): Promise<Settled> {
	const settled = await eachFolder(ids, (id) =>
		api.put(`/stash-boxes/enrichment/folder/${encodeURIComponent(id)}/keep-local`, {
			body: { kept_local: kept }
		})
	);
	tellOnce(
		settled,
		{
			went: (folders) =>
				kept
					? ["Sift won't ask the stash-boxes about the files in ", ...folders]
					: [...folders, ' can be enriched from a stash-box again'],
			not: 'changed'
		},
		at.nameOf
	);
	return settled;
}

/** "Don't swap" on every picked folder, or off, each written for the reason above. */
export async function keepFoldersFromSwaps(
	ids: readonly string[],
	kept: boolean,
	at: PickedAt
): Promise<Settled> {
	const settled = await eachFolder(ids, (id) => setKeptFromSwaps('folder', id, kept));
	tellOnce(
		settled,
		{
			went: (folders) =>
				kept
					? ["Sift won't offer ", ...folders, ' in a swap, or any file inside']
					: [...folders, ' can be offered in a swap again'],
			not: 'changed'
		},
		at.nameOf
	);
	return settled;
}

/** The vault write for a whole pick, in the shape `setHidden` takes (`setMany`), so hiding keeps
 *  its PIN and its Undo. One at a time, deepest first: a subfolder hidden after the folder holding
 *  it may already be out of reach. Nothing going is the first refusal, thrown for `setHidden` to
 *  word; part going is said in `reason`, which names what stayed. */
export function hideFoldersWith(
	write: (id: string, vault: boolean) => Promise<StillHidden | void>,
	at: Pick<PickedAt, 'parentOf' | 'nameOf'>
): (ids: string[], vault: boolean) => Promise<BulkWriteDone & StillHidden> {
	return async (ids, vault) => {
		const order = hidingOrder(ids, at.parentOf, vault);
		let still = 0;
		const each = async (id: string) => {
			still += (await write(id, vault))?.still_hidden ?? 0;
		};
		const settled = await eachFolder(order, each, 1);
		if (settled.done.length === 0 && settled.failed.length > 0) throw settled.first;
		const went = vault ? 'hidden' : 'unhidden';
		const stayed = settled.failed.length === 1 ? 'stayed as it was' : 'stayed as they were';
		const done = namesOf(settled.done, at.nameOf);
		const left = still > 0 ? wordsOf(stillInHidden(still, done)) : '.';
		const reason =
			settled.failed.length === 0
				? null
				: `${namesOf(settled.failed, at.nameOf)} ${stayed}. ${done} ${settled.done.length === 1 ? 'was' : 'were'} ${went}${left}`;
		return {
			changed: settled.done.length,
			skipped: settled.failed.length,
			reason,
			reason_many: reason,
			vault_locked: false,
			still_hidden: still
		};
	};
}

/** What a row's menu acts on: everything picked, in the screen's order, when the row is one of
 *  them; that row alone when it is not, however much else is picked. The walls' rule. */
export function actsOn(
	picked: Pick<Selection, 'has' | 'ordered'>,
	id: string,
	order: readonly string[]
): string[] {
	return picked.has(id) ? picked.ordered(order) : [id];
}

/** The folder a path sits in, or nothing for a drive's own top. */
export function parentPath(path: string): string | null {
	const cut = Math.max(path.lastIndexOf('\\'), path.lastIndexOf('/'));
	return cut <= 0 ? null : path.slice(0, cut);
}

/** The one folder every picked library folder sits in, for Change location over all of them;
 *  nothing when they sit in different places, or when a pick is not a library folder at all. */
export function sharedPlace(paths: readonly (string | undefined)[]): string | null {
	if (paths.length < 2 || paths.some((path) => path === undefined)) return null;
	const places = new Set(paths.map((path) => parentPath(path!)));
	if (places.size !== 1) return null;
	return [...places][0];
}
