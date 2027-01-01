// SPDX-License-Identifier: AGPL-3.0-or-later

import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { undoDecision } from '$lib/api/history';
import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import type { Verb } from '$lib/components/common/verbs';
import { counted } from '$lib/entity/entity-counts';
import { toasts } from '$lib/shell/toasts.svelte';
import { foldersSaid, namesOf } from './folders-picked';

type Pressed = components['schemas']['SetsFromFolders'];
type Left = components['schemas']['FolderLeft'];
export type Zip = components['schemas']['ZipInFolder'];

export function createSetVerb(run: () => void): Verb {
	return {
		id: 'create-set',
		label: 'Create a Photo Set',
		icon: 'photo_library',
		group: 'file',
		run
	};
}

type Words = (string | ToastPiece)[];

function setsSaid(created: Pressed['created']): Words {
	if (created.length !== 1) return [`${counted(created.length)} Photo Sets`];
	const [one] = created;
	return ['the Photo Set ', thing('photo_set', one.id, one.name)];
}

export function leftSaid(left: readonly Left[]): string[] {
	const by = (why: Left['why']) => left.filter((one) => one.why === why);
	const named = (some: Left[]) =>
		namesOf(
			some.map((one) => one.name),
			(name) => name
		);
	const out: string[] = [];
	const already = by('already');
	if (already.length === 1) out.push(`${named(already)} is already a Photo Set`);
	if (already.length > 1) out.push(`${named(already)} are already Photo Sets`);
	const empty = by('no_photos');
	const emptyFolders = empty.filter((one) => !one.zip);
	if (emptyFolders.length > 0) {
		const has =
			emptyFolders.length === 1
				? "doesn't have any photos of its own"
				: 'have no photos of their own';
		out.push(
			`${named(emptyFolders)} ${has}`,
			'A Photo Set only includes the photos directly in a folder, not in its subfolders'
		);
	}
	const emptyZips = empty.filter((one) => one.zip);
	if (emptyZips.length > 0) {
		const has = emptyZips.length === 1 ? 'has no photos in it' : 'have no photos in them';
		out.push(`${named(emptyZips)} ${has}`);
	}
	const gone = by('not_found');
	const goneFolders = gone.filter((one) => !one.zip).length;
	const goneZips = gone.filter((one) => one.zip);
	if (goneFolders > 0 || goneZips.length > 0) {
		const whose = [
			...(goneFolders > 0 ? [foldersSaid(goneFolders)] : []),
			...(goneZips.length > 0 ? [named(goneZips)] : [])
		];
		const is = goneFolders + goneZips.length === 1 ? 'is' : 'are';
		out.push(
			`${whose.join(' and ')} ${is} missing or not connected`,
			"Open the folder again to see what's there now"
		);
	}
	return out;
}

function fillingSaid(created: Pressed['created']): Words[] {
	const filling = created.filter((one) => one.filling);
	if (filling.length === 0) return [];
	const pictures = filling.reduce((sum, one) => sum + one.pictures, 0);
	const said = pictures === 1 ? '1 picture' : `${counted(pictures)} pictures`;
	const sets = created.length === 1 ? 'the Photo Set' : 'the Photo Sets';
	return [[`Adding ${said} to ${sets}`]];
}

function inSentences(sentences: readonly Words[]): Words {
	if (sentences.length === 1) return sentences[0];
	return sentences.flatMap((one, at) => [...one, at < sentences.length - 1 ? '. ' : '.']);
}

export function tellCreated(pressed: Pressed, onundone: () => void): void {
	const left = leftSaid(pressed.left).map((one) => [one]);
	if (pressed.created.length === 0 || pressed.receipt === null) {
		toasts.show(left.length ? inSentences(left) : 'No Photo Set was created', { tone: 'info' });
		return;
	}
	const receipt = pressed.receipt;
	const made = pressed.created;
	toasts.show(inSentences([['Created ', ...setsSaid(made)], ...fillingSaid(made), ...left]), {
		tone: left.length ? 'info' : 'success',
		action: { label: 'Undo', run: () => void undo(receipt, made.length, onundone) }
	});
}

async function undo(receipt: string, made: number, onundone: () => void): Promise<void> {
	try {
		const put = await undoDecision(receipt);
		const whole = made === 1 ? 'Removed the Photo Set' : `Removed ${counted(made)} Photo Sets`;
		const kept = put.pieces?.length ? put.pieces : put.said;
		toasts.show(kept ?? (put.undone ? whole : 'There was nothing left to undo'));
		onundone();
	} catch (failure) {
		const why = failure instanceof ApiError ? failure.detail : null;
		toasts.show(why ?? "Sift couldn't undo creating the Photo Sets", { tone: 'error', failure });
	}
}

export async function createSetsFrom(
	ids: readonly string[],
	onchanged: () => void,
	zips: readonly Zip[] = []
): Promise<void> {
	try {
		const pressed = await api.post<Pressed>('/photo-sets/from-folders', {
			body: {
				folder_ids: [...ids],
				zips: zips.map((one) => ({ folder_id: one.folder_id, name: one.name }))
			}
		});
		tellCreated(pressed, onchanged);
		if (pressed.created.length) onchanged();
	} catch (failure) {
		const why = failure instanceof ApiError ? failure.detail : null;
		toasts.show(why ?? 'No Photo Set could be created', { tone: 'error', failure });
	}
}

export function zipKey(zip: Zip): string {
	return `zip:${zip.name}`;
}

export async function zipsIn(folderId: string): Promise<Zip[]> {
	const said = await api.get<components['schemas']['ZipsInFolder']>('/photo-sets/zips', {
		query: { folder: folderId }
	});
	return said.zips;
}
