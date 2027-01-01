// SPDX-License-Identifier: AGPL-3.0-or-later
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { filesNamed, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted, filesSaid } from '$lib/entity/entity-counts';

export type RenamePreview = components['schemas']['RenamePreview'];
export type RenameRow = components['schemas']['RenameRow'];
type RenameDone = components['schemas']['RenameBatchDone'];
export type OnClash = 'number' | 'skip';

export const MOST_FILES = 1000;

export const STARTING_TEMPLATE = '{name} {n}';

const ONE_FILE_TEMPLATE = '{name}';

export function startingTemplate(count: number): string {
	return count === 1 ? ONE_FILE_TEMPLATE : STARTING_TEMPLATE;
}

export const ON_CLASH: { value: OnClash; label: string }[] = [
	{ value: 'number', label: 'Add the next number' },
	{ value: 'skip', label: "Don't rename the file" }
];

export const WORD_ORDER = ['name', 'n', 'creator', 'site', 'title', 'date', 'time', 'posted', 'id'];

export async function previewRename(
	assetIds: readonly string[],
	template: string,
	onClash: OnClash,
	copy: string | null
): Promise<RenamePreview> {
	return api.post<RenamePreview>('/organize/rename/preview', {
		body: { asset_ids: [...assetIds], template, on_clash: onClash, location_id: copy }
	});
}

export async function applyRename(
	assetIds: readonly string[],
	template: string,
	onClash: OnClash,
	copy: string | null
): Promise<RenameDone> {
	return api.post<RenameDone>('/organize/rename', {
		body: { asset_ids: [...assetIds], template, on_clash: onClash, location_id: copy }
	});
}

export async function folderFiles(folderId: string): Promise<string[]> {
	const ids: string[] = [];
	for (let offset = 0; offset < MOST_FILES; offset += PAGE) {
		const page = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
			query: { in: folderId, depth: 'direct', sort: 'name_az', limit: PAGE, offset }
		});
		ids.push(...page.items.map((item) => item.id));
		if (page.items.length < PAGE || ids.length >= page.total) break;
	}
	return ids.slice(0, MOST_FILES);
}

const PAGE = 200;

const SEPARATOR = ' ';
const ENDS_IN_A_WORD = /[\p{L}\p{N}}]$/u;
const STARTS_WITH_A_WORD = /^[\p{L}\p{N}{]/u;

export function insertWord(
	text: string,
	from: number,
	to: number,
	word: string
): { text: string; caret: number } {
	const before = text.slice(0, from);
	const after = text.slice(to);
	const lead = ENDS_IN_A_WORD.test(before) ? SEPARATOR : '';
	const token = `{${word}}`;
	const tail = STARTS_WITH_A_WORD.test(after) ? SEPARATOR : '';
	return {
		text: before + lead + token + tail + after,
		caret: before.length + lead.length + token.length
	};
}

export function summary(preview: RenamePreview, onClash: OnClash): string {
	const said: string[] = [];
	if (preview.renaming === 0) said.push('No files get a new name.');
	else if (preview.renaming === preview.total)
		said.push(
			preview.total === 1
				? 'The file gets a new name.'
				: `All ${filesSaid(preview.total)} get new names.`
		);
	else said.push(`${counted(preview.renaming)} of ${filesSaid(preview.total)} get new names.`);
	if (preview.numbered > 0)
		said.push(
			preview.numbered === 1
				? 'One name already exists, so Sift adds the next number to it.'
				: `${counted(preview.numbered)} names already exist, so Sift adds the next number to each one.`
		);
	const leftAlone = preview.clashes - preview.numbered;
	if (onClash === 'skip' && leftAlone > 0)
		said.push(
			leftAlone === 1
				? 'One name already exists, so that file keeps its current name.'
				: `${counted(leftAlone)} names already exist, so those files keep their current names.`
		);
	if (preview.refused > 0)
		said.push(
			preview.refused === 1
				? "Sift can't rename one file."
				: `Sift can't rename ${counted(preview.refused)} files.`
		);
	return said.join(' ');
}

export function renamedSaid(done: RenameDone, before: string): ToastPiece[] {
	if (done.renamed !== 1 || !done.first) return [{ text: `Renamed ${filesSaid(done.renamed)}` }];
	const now = thing('asset', done.first.asset_id, done.first.name);
	return before ? [{ text: `Renamed ${before} to ` }, now] : [{ text: 'Renamed a file to ' }, now];
}

export function keptSaid(done: RenameDone): ToastPiece[] {
	const kept = done.kept ?? [];
	if (kept.length === 0) return [];
	const files = kept.map((one) => ({ id: one.asset_id, name: one.name }));
	const why =
		kept.length === 1
			? kept[0].reason
			: (done.kept_because ?? 'Rename one of them separately to see why.');
	return [
		...filesNamed(files),
		{ text: kept.length === 1 ? ` kept its name. ${why}` : ` kept their names. ${why}` }
	];
}

export function rowNote(row: RenameRow): string | null {
	switch (row.state) {
		case 'numbered':
			return 'Name exists, number added';
		case 'taken':
			return 'Name taken';
		case 'twice':
			return 'Another file already has this name';
		case 'same':
			return 'Keeps its name';
		case 'refused':
			return row.reason ?? "Can't be renamed";
		default:
			return null;
	}
}
