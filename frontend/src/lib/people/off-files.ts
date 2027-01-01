// SPDX-License-Identifier: AGPL-3.0-or-later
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

export const SEE_WHICH = [
	'. See which in ',
	place('History', settingsPath({ section: 'tasks', key: 'activity.decisions' })),
	'.'
] as const;

function shorter(piece: ToastPiece): ToastPiece {
	return piece.kind === 'asset' ? { ...piece, text: shortName(piece.text) } : piece;
}

function facesNaming(count: number, name: string): string {
	return `${counted(count)} ${count === 1 ? 'face' : 'faces'} of ${name}`;
}

export function clearsNames(faces: number, name: string, files = 1, asked = 1): string {
	const where =
		asked === 1
			? 'this file'
			: files === asked
				? `these ${filesSaid(files)}`
				: `${counted(files)} of these ${filesSaid(asked)}`;
	return `This also clears the name from ${facesNaming(faces, name)} in ${where}.`;
}

export type NamingFaces = { faces: number; files: HistoryLink[] };

const MOST_PER_ASK = 500;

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
