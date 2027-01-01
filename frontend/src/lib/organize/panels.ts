import type { Component } from 'svelte';

import PileDetail from '$lib/components/faces/PileDetail.svelte';
import SuggestionsPanel from '$lib/components/organize/SuggestionsPanel.svelte';
import FaceGroupsPanel from '$lib/components/organize/FaceGroupsPanel.svelte';
import ChainDetail from '$lib/components/organize/ChainDetail.svelte';
import IdentifiedForPerson from '$lib/components/organize/IdentifiedForPerson.svelte';
import FiledPanel from '$lib/components/organize/FiledPanel.svelte';
import ShowingOthersPanel from '$lib/components/organize/ShowingOthersPanel.svelte';
import FilenamesPanel from '$lib/components/organize/FilenamesPanel.svelte';
import FolderPanel from '$lib/components/organize/FolderPanel.svelte';
import IdentifiedPanel from '$lib/components/organize/IdentifiedPanel.svelte';
import CopiesPanel from '$lib/components/organize/CopiesPanel.svelte';
import DuplicatesPanel from '$lib/components/organize/DuplicatesPanel.svelte';
import UsernamePanel from '$lib/components/organize/UsernamePanel.svelte';
import QuarantinePanel from '$lib/components/organize/QuarantinePanel.svelte';
import SkippedPanel from '$lib/components/organize/SkippedPanel.svelte';
import TaggerPanel from '$lib/components/organize/TaggerPanel.svelte';
import LinkedPanel from '$lib/components/organize/LinkedPanel.svelte';
import UndecidedPanel from '$lib/components/organize/UndecidedPanel.svelte';
import StudiosPanel from '$lib/components/organize/StudiosPanel.svelte';

import { DUPLICATES, TO_NAME } from './addresses';
import {
	COPIES,
	needsWiderWindow,
	WAS_DISCARDED,
	WAS_IGNORED,
	WAS_TO_CHECK,
	WAS_UNIDENTIFIED
} from './wide-only';
import { WIDER_WINDOW_TITLE } from '$lib/shell/wider-window';

export { needsWiderWindow };

export const FOLDERS = 'folders';
const FILED = 'filed';
const SHOWING_OTHERS = 'showing-others';
const FILENAMES = 'filenames';
const FACES = 'faces';
const PEOPLE_KNOWN = 'known-people';
export const USERNAMES = 'usernames';
const WAS_HANDLES = 'handles';
const TAGGER = 'tagger';
const LINKED = 'linked';
const UNDECIDED = 'undecided';
const STUDIOS = 'studios';
const WAS_IDENTIFIED = 'identified';
const WAS_LOOK_ALIKES = 'look-alikes';
const QUARANTINE = 'quarantine';
const SKIPPED = 'skipped';

const PANELS: Record<string, Component> = {
	[FOLDERS]: FolderPanel,
	[SHOWING_OTHERS]: ShowingOthersPanel,
	[FILED]: FiledPanel,
	[FILENAMES]: FilenamesPanel,
	[FACES]: SuggestionsPanel,
	[TO_NAME]: FaceGroupsPanel,
	[PEOPLE_KNOWN]: IdentifiedPanel,
	[USERNAMES]: UsernamePanel,
	[TAGGER]: TaggerPanel,
	[LINKED]: LinkedPanel,
	[UNDECIDED]: UndecidedPanel,
	[STUDIOS]: StudiosPanel,
	[DUPLICATES]: DuplicatesPanel,
	[COPIES]: CopiesPanel,
	[QUARANTINE]: QuarantinePanel,
	[SKIPPED]: SkippedPanel
};

export const ADMINS_ONLY = 'Only an admin of this library can use Organize.';

export const WIDER_WINDOW = {
	title: WIDER_WINDOW_TITLE,
	body: 'You need a larger screen to compare duplicates side by side. Open this page on a computer or tablet.'
};

export const ON_A_WIDER_WINDOW = 'Review these on a computer or tablet.';

const DETAILS: Record<string, Component> = {
	[TO_NAME]: PileDetail,
	[WAS_TO_CHECK]: PileDetail,
	[PEOPLE_KNOWN]: IdentifiedForPerson,
	[WAS_UNIDENTIFIED]: PileDetail,
	...Object.fromEntries([...WAS_DISCARDED].map((name) => [name, PileDetail])),
	[WAS_IDENTIFIED]: IdentifiedForPerson,
	[DUPLICATES]: ChainDetail
};

export function movedTo(queue: string | undefined): string | null {
	if (queue === undefined) return null;
	if (queue === WAS_UNIDENTIFIED || WAS_DISCARDED.has(queue)) return TO_NAME;
	if (queue === WAS_HANDLES) return USERNAMES;
	if (queue === WAS_LOOK_ALIKES || queue === WAS_TO_CHECK) return FACES;
	return queue === WAS_IDENTIFIED ? PEOPLE_KNOWN : null;
}

export function movedAddress(queue: string | undefined, search: string): string | null {
	const now = movedTo(queue);
	if (now === null) return null;
	const carried = new URLSearchParams(search);
	if (WAS_DISCARDED.has(queue ?? '')) carried.set('show', 'discarded');
	const asked = carried.toString();
	return asked ? `/organize/${now}?${asked}` : `/organize/${now}`;
}

export function itemMovedTo(queue: string | undefined): string | null {
	return queue === WAS_TO_CHECK ? TO_NAME : movedTo(queue);
}

export function panelFor(queue: string): Component | undefined {
	return PANELS[queue];
}

export function detailFor(queue: string): Component | undefined {
	return DETAILS[queue];
}

export function canOpen(queue: string): boolean {
	return queue in PANELS;
}

export function wayIn(queue: { name: string; opens?: string | null }): string | null {
	if (queue.opens) return queue.opens;
	return canOpen(queue.name) ? `/organize/${queue.name}` : null;
}

export function drawnOnAPhone<T extends { name: string; pending: boolean }>(
	queues: readonly T[]
): T | undefined {
	return queues.find((one) => one.pending && !needsWiderWindow(one.name));
}
