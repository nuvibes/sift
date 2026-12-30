// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a press that added files says: the one file by its name, which opens it, or how many. */
import type { components } from '$lib/api/schema';
import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { filesSaid } from '$lib/entity/entity-counts';
import type { BulkWriteDone } from './bulk';

/** The server's answer to a press that puts files on or in one thing: `only` is the one file it
 * added, and absent where the press added none or several. */
export type FilesAdded = BulkWriteDone &
	Partial<Pick<components['schemas']['FilesAddedStarted'], 'only'>>;

/** "a.mp4", linked, or "3 files"; `many` counts them in the wall's own noun. */
export function addedFiles(
	done: FilesAdded,
	many: (count: number) => string = filesSaid
): ToastPiece {
	const one = done.only;
	return one ? thing('asset', one.id, one.name) : { text: many(done.changed) };
}

/** That nothing moved, for one file or for several. */
export function staysPut(done: FilesAdded): string {
	return done.changed === 1
		? '. The file stays in its folder.'
		: '. Every file stays in its folder.';
}
