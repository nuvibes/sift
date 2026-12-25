// SPDX-License-Identifier: AGPL-3.0-or-later
/* What taking a person off files says, wherever it was pressed: one message, and one Undo that puts
 * back the files and the names on their faces. */
import { api } from '$lib/api/client';
import type { HistoryLink } from '$lib/components/common/history';
import { place, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted, filesSaid } from '$lib/entity/entity-counts';
import { shortName } from '$lib/entity/short-name';
import { announceSkipped } from '$lib/library/bulk';
import { libraryChanges } from '$lib/library/changes.svelte';
import { addedFiles } from '$lib/library/files-added';
import { decided } from '$lib/organize/organize.svelte';
import { settingsPath } from '$lib/settings-ui/sections';
import type { PeopleAssigned } from './people.svelte';

/** After a count: where History lists each one, under Show each. */
export const SEE_WHICH = [
	'. See which in ',
	place('History', settingsPath({ section: 'tasks', key: 'activity.decisions' })),
	'.'
] as const;

/** A file's name short enough for a message; a count is left as it is. */
function shorter(piece: ToastPiece): ToastPiece {
	return piece.kind === 'asset' ? { ...piece, text: shortName(piece.text) } : piece;
}

/** "1 face of Ada", or "3 faces of Ada". */
function facesNaming(count: number, name: string): string {
	return `${counted(count)} ${count === 1 ? 'face' : 'faces'} of ${name}`;
}

/** What a removal clears besides the files: `files` of the `asked` hold a face with the name. */
export function clearsNames(faces: number, name: string, files = 1, asked = 1): string {
	const where =
		asked === 1
			? 'this file'
			: files === asked
				? `these ${filesSaid(files)}`
				: `${counted(files)} of these ${filesSaid(asked)}`;
	return `This also clears the name from ${facesNaming(faces, name)} in ${where}.`;
}

/** The faces that carry one person's name in some files, and the files holding them. */
export type NamingFaces = { faces: number; files: HistoryLink[] };

/** The most files one question may name: the server's cap. */
const MOST_PER_ASK = 500;

/** Asked once for the selection, in the server's largest batch where it is larger. */
export async function facesNamingIn(
	ids: readonly string[],
	personId: string
): Promise<NamingFaces> {
	const found: NamingFaces = { faces: 0, files: [] };
	for (let at = 0; at < ids.length; at += MOST_PER_ASK) {
		const page = await api.post<NamingFaces>('/faces/naming', {
			body: { person_id: personId, asset_ids: ids.slice(at, at + MOST_PER_ASK) }
		});
		found.faces += page.faces;
		found.files.push(...page.files);
	}
	return found;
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
				shorter(addedFiles(done)),
				one ? ' was removed from ' : ' were removed from ',
				thing('person', person.id, person.name),
				...(done.faces > 0
					? [`. The name was also cleared from ${went} in ${one ? 'the file' : 'the files'}`]
					: []),
				...(!one && done.decision_ids.length > 0 ? SEE_WHICH : done.faces > 0 ? ['.'] : [])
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
