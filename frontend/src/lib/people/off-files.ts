// SPDX-License-Identifier: AGPL-3.0-or-later
/* What taking a person off files says, wherever it was pressed: one message, and one Undo that puts
 * back the files and the names on their faces. */
import { thing } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import { announceSkipped } from '$lib/library/bulk';
import { libraryChanges } from '$lib/library/changes.svelte';
import { addedFiles } from '$lib/library/files-added';
import { decided } from '$lib/organize/organize.svelte';
import type { PeopleAssigned } from './people.svelte';

/** "1 face of Ada", or "3 faces of Ada". */
export function facesNaming(count: number, name: string): string {
	return `${counted(count)} ${count === 1 ? 'face' : 'faces'} of ${name}`;
}

/** Say what came off with its Undo, then what was refused. `undone` follows the Undo. */
export function saidOff(
	person: { id: string; name: string },
	done: PeopleAssigned,
	undone?: () => void
): void {
	libraryChanges.changed();
	if (done.changed > 0) {
		const one = done.changed === 1;
		const went = done.faces === 1 ? '1 face' : `${counted(done.faces)} faces`;
		decided(
			[
				addedFiles(done),
				one ? ' was removed from ' : ' were removed from ',
				thing('person', person.id, person.name),
				...(done.faces > 0
					? [`. The name was also cleared from ${went} in ${one ? 'the file' : 'the files'}.`]
					: [])
			],
			done.decision_ids,
			{
				after: () => {
					libraryChanges.changed();
					undone?.();
				}
			}
		);
	}
	announceSkipped(done);
}
