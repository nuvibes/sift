// SPDX-License-Identifier: AGPL-3.0-or-later
/* Create a Photo Set of each chosen folder: one press, one set a folder, one toast that says what
 * was created and why any folder was left, and an Undo that takes back only what this press made. */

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

/** The row, the same for one folder and for several: each becomes a set of its own. */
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

/** "the Photo Set Beach", its name a piece that opens it; "3 Photo Sets". */
function setsSaid(created: Pressed['created']): Words {
	if (created.length !== 1) return [`${counted(created.length)} Photo Sets`];
	const [one] = created;
	return ['the Photo Set ', thing('photo_set', one.id, one.name)];
}

/** The sentences a press's left folders earn, one reason at a time, each without its full stop. */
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
	if (empty.length > 0) {
		const has = empty.length === 1 ? 'has no photos of its own' : 'have no photos of their own';
		out.push(`${named(empty)} ${has}`, 'A Photo Set holds the photos directly in a folder');
	}
	const gone = by('not_found');
	if (gone.length > 0) {
		const is = gone.length === 1 ? 'is' : 'are';
		out.push(
			`${foldersSaid(gone.length)} ${is} gone or out of reach`,
			"Open the folder again to see what's there now"
		);
	}
	return out;
}

/** " \u2014 adding 6,000 pictures to it": where the press left pictures to be put in behind it. */
function fillingSaid(created: Pressed['created']): string[] {
	const filling = created.filter((one) => one.filling);
	if (filling.length === 0) return [];
	const pictures = filling.reduce((sum, one) => sum + one.pictures, 0);
	const said = pictures === 1 ? '1 picture' : `${counted(pictures)} pictures`;
	return [` \u2014 adding ${said} to ${created.length === 1 ? 'it' : 'them'}`];
}

/** Sentences as one toast: a lone sentence takes no full stop, several take one each. */
function inSentences(sentences: readonly Words[]): Words {
	if (sentences.length === 1) return sentences[0];
	return sentences.flatMap((one, at) => [...one, at < sentences.length - 1 ? '. ' : '.']);
}

/** What the press came to, in one toast, with Undo while anything was created. */
export function tellCreated(pressed: Pressed, onundone: () => void): void {
	const left = leftSaid(pressed.left).map((one) => [one]);
	if (pressed.created.length === 0 || pressed.receipt === null) {
		toasts.show(left.length ? inSentences(left) : 'No Photo Set was created', { tone: 'info' });
		return;
	}
	const receipt = pressed.receipt;
	const made = pressed.created;
	toasts.show(inSentences([['Created ', ...setsSaid(made), ...fillingSaid(made)], ...left]), {
		tone: left.length ? 'info' : 'success',
		action: { label: 'Undo', run: () => void undo(receipt, made.length, onundone) }
	});
}

async function undo(receipt: string, made: number, onundone: () => void): Promise<void> {
	try {
		const put = await undoDecision(receipt);
		const whole = made === 1 ? 'Removed the Photo Set' : `Removed ${counted(made)} Photo Sets`;
		toasts.show(put.said ?? (put.undone ? whole : 'There was nothing left to undo'));
		onundone();
	} catch (failure) {
		const why = failure instanceof ApiError ? failure.detail : null;
		toasts.show(why ?? "That couldn't be undone", { tone: 'error' });
	}
}

/** Press it: one set of each folder that can be one, said once. */
export async function createSetsFrom(ids: readonly string[], onchanged: () => void): Promise<void> {
	try {
		const pressed = await api.post<Pressed>('/photo-sets/from-folders', {
			body: { folder_ids: [...ids] }
		});
		tellCreated(pressed, onchanged);
		if (pressed.created.length) onchanged();
	} catch (failure) {
		const why = failure instanceof ApiError ? failure.detail : null;
		toasts.show(why ?? 'No Photo Set could be created', { tone: 'error' });
	}
}
