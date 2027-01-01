import type { Verb } from '$lib/components/common/verbs';
import type { IconName } from '$lib/design/icons';

export const DISCARD_ICON: IconName = 'remove';

export const ONE_FACE_SAYS: Readonly<Record<'set-aside' | 'remove', string>> = {
	'set-aside': 'Stop Sift from asking who this is. You can restore the face in Discarded groups.',
	remove:
		"Permanently delete this if it isn't a face, or if it's too blurry to recognize. This doesn't change the file."
};

export function oneFaceSays(id: string): string | undefined {
	return id === 'set-aside' || id === 'remove' ? ONE_FACE_SAYS[id] : undefined;
}

export interface FaceVerbHandlers {
	showGroup?: (ids: string[]) => void;
	name?: (ids: string[]) => void;
	agree?: (ids: string[]) => void;
	undo?: (ids: string[]) => void;
	who?: string;
	move?: (ids: string[]) => void;
	setAside?: (ids: string[]) => void;
	restore?: (ids: string[]) => void;
	remove?: (ids: string[]) => void;
}

export function faceVerbs(handlers: FaceVerbHandlers): Verb[] {
	const verbs: Verb[] = [];

	if (handlers.showGroup) {
		verbs.push({
			id: 'show-group',
			label: 'Show the face group',
			icon: 'inbox',
			group: 'open',
			run: handlers.showGroup
		});
	}

	if (handlers.name) {
		verbs.push({
			id: 'name',
			label: 'Add as Person',
			icon: 'person_add',
			group: 'file',
			primary: true,
			run: handlers.name
		});
	}
	if (handlers.agree) {
		verbs.push({
			id: 'agree',
			label: 'Confirm name',
			icon: 'check',
			group: 'file',
			primary: true,
			run: handlers.agree
		});
	}
	if (handlers.undo) {
		verbs.push({
			id: 'undo',
			label: handlers.who ? `Clear the name ${handlers.who}` : 'Clear the name',
			icon: 'person_remove',
			group: 'file',
			run: handlers.undo
		});
	}
	if (handlers.move) {
		verbs.push({
			id: 'move',
			label: 'Move to another group',
			icon: 'call_split',
			group: 'change',
			run: handlers.move
		});
	}
	if (handlers.setAside) {
		verbs.push({
			id: 'set-aside',
			label: 'Discard',
			icon: DISCARD_ICON,
			group: 'change',
			run: handlers.setAside
		});
	}
	if (handlers.restore) {
		verbs.push({
			id: 'restore',
			label: 'Restore',
			icon: 'history',
			group: 'change',
			run: handlers.restore
		});
	}
	if (handlers.remove) {
		verbs.push({
			id: 'remove',
			label: 'Delete',
			icon: 'delete',
			filled: true,
			destructive: true,
			run: handlers.remove
		});
	}

	return verbs;
}

interface PileVerbHandlers {
	name?: (ids: string[]) => void;
	nameElsewhere?: string;
	setAside?: (ids: string[]) => void;
	restore?: (ids: string[]) => void;
	remove?: (ids: string[]) => void;
}

export function pileVerbs(handlers: PileVerbHandlers): Verb[] {
	const verbs: Verb[] = [];

	if (handlers.name || handlers.nameElsewhere) {
		verbs.push({
			id: 'name',
			label: 'Add as Person',
			icon: 'person_add',
			group: 'file',
			primary: true,
			run: handlers.name,
			disabled: handlers.name === undefined,
			why: handlers.name === undefined ? handlers.nameElsewhere : undefined
		});
	}
	if (handlers.setAside) {
		verbs.push({
			id: 'set-aside',
			label: 'Discard',
			icon: DISCARD_ICON,
			group: 'change',
			run: handlers.setAside
		});
	}
	if (handlers.restore) {
		verbs.push({
			id: 'restore',
			label: 'Restore',
			icon: 'history',
			group: 'change',
			run: handlers.restore
		});
	}
	if (handlers.remove) {
		verbs.push({
			id: 'remove',
			label: 'Delete',
			icon: 'delete',
			filled: true,
			destructive: true,
			run: handlers.remove
		});
	}

	return verbs;
}
