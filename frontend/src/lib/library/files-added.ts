// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '$lib/api/schema';
import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { filesSaid } from '$lib/entity/entity-counts';
import type { BulkWriteDone } from './bulk';

export type FilesAdded = BulkWriteDone &
	Partial<Pick<components['schemas']['FilesAddedStarted'], 'only'>>;

export function addedFiles(
	done: FilesAdded,
	many: (count: number) => string = filesSaid
): ToastPiece {
	const one = done.only;
	return one ? thing('asset', one.id, one.name) : { text: many(done.changed) };
}

export function staysPut(done: FilesAdded): string {
	return done.changed === 1
		? '. The file stays in its folder.'
		: '. Every file stays in its folder.';
}
