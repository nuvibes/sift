// SPDX-License-Identifier: AGPL-3.0-or-later

import { api, ApiError } from '$lib/api/client';
import { faultIn } from '$lib/api/fault';
import type { BulkWriteDone } from '$lib/library/bulk';
import { stillInHidden, type StillHidden } from '$lib/library/hiding';
import { setKeptFromSwaps } from '$lib/components/swap/swap';
import type { Selection } from '$lib/components/common/selection.svelte';
import { counted } from '$lib/entity/entity-counts';
import { thing, wordsOf, type ToastPiece } from '$lib/components/common/toast-pieces';
import { toasts } from '$lib/shell/toasts.svelte';

export const AT_ONCE = 4;

type ParentOf = (id: string) => string | null | undefined;

function above(id: string, parentOf: ParentOf): string[] {
	const out: string[] = [];
	for (let up = parentOf(id); up && !out.includes(up); up = parentOf(up)) out.push(up);
	return out;
}

export function uncovered(ids: readonly string[], parentOf: ParentOf): string[] {
	const picked = new Set(ids);
	return ids.filter((id) => !above(id, parentOf).some((up) => picked.has(up)));
}

export function hidingOrder(ids: readonly string[], parentOf: ParentOf, hide: boolean): string[] {
	const depth = new Map(ids.map((id) => [id, above(id, parentOf).length]));
	const sign = hide ? -1 : 1;
	return [...ids].sort((one, other) => sign * ((depth.get(one) ?? 0) - (depth.get(other) ?? 0)));
}

export interface Settled {
	done: string[];
	failed: string[];
	first?: unknown;
}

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

export function namesOf(ids: readonly string[], nameOf: (id: string) => string): string {
	const names = ids.slice(0, 3).map(nameOf);
	const more = ids.length - names.length;
	if (more > 0) return `${names.join(', ')} and ${counted(more)} more`;
	if (names.length < 2) return names[0] ?? '';
	return `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
}

export function foldersSaid(count: number): string {
	return `${counted(count)} ${count === 1 ? 'folder' : 'folders'}`;
}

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

type Words = (string | ToastPiece)[];

interface Said {
	went: (folders: Words) => Words;
	not: string;
}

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
		const why = first instanceof ApiError && !faultIn(first) ? first.detail : null;
		toasts.show(why ? [...missed, `. ${why}`] : missed, {
			tone: 'error',
			partFailure: first
		});
		return;
	}
	toasts.show([...went, '. ', ...missed, '.'], { tone: 'info', partFailure: settled.first });
}

interface FolderPlace {
	rootId: string;
	top: boolean;
}

export interface PickedAt {
	parentOf: ParentOf;
	nameOf: (id: string) => string;
	placeOf: (id: string) => FolderPlace | undefined;
}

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

export async function enrichFolders(ids: readonly string[], at: PickedAt): Promise<Settled> {
	const reached = uncovered(ids, at.parentOf);
	const settled = await eachFolder(reached, (folder) =>
		api.post('/stash-boxes/scan', { body: { folder, auto: true } })
	);
	tellOnce(
		settled,
		{
			went: (folders) => ['Looking up the files in ', ...folders, ' on your stash-boxes'],
			not: 'asked about'
		},
		at.nameOf
	);
	return settled;
}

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
					? ["Sift won't look up the files in ", ...folders]
					: ['Sift can look up ', ...folders, ' on your stash-boxes again'],
			not: 'changed'
		},
		at.nameOf
	);
	return settled;
}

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
					? ["You can't add ", ...folders, ' or any file inside to a Swap']
					: ['You can add ', ...folders, ' to a Swap again'],
			not: 'changed'
		},
		at.nameOf
	);
	return settled;
}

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
		const stayed = "didn't change";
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

export function actsOn(
	picked: Pick<Selection, 'has' | 'ordered'>,
	id: string,
	order: readonly string[]
): string[] {
	return picked.has(id) ? picked.ordered(order) : [id];
}

export function parentPath(path: string): string | null {
	const cut = Math.max(path.lastIndexOf('\\'), path.lastIndexOf('/'));
	return cut <= 0 ? null : path.slice(0, cut);
}

export function sharedPlace(paths: readonly (string | undefined)[]): string | null {
	if (paths.length < 2 || paths.some((path) => path === undefined)) return null;
	const places = new Set(paths.map((path) => parentPath(path!)));
	if (places.size !== 1) return null;
	return [...places][0];
}
