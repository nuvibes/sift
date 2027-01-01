import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { settingChanges } from '$lib/library/changes.svelte';

const held = $state<Record<string, string>>({});

let reading: Promise<void> | null = null;
let unread = false;

export function recallInterfaceState(): Promise<void> {
	if (reading) return reading;
	reading = (async () => {
		try {
			const answer = await api.get<components['schemas']['InterfaceState']>('/settings/interface');
			for (const [key, value] of Object.entries(answer.state)) held[key] = value;
		} catch {
			unread = true;
		}
	})();
	return reading;
}

function valueOf(key: string): string {
	return held[key] ?? '';
}

export function rereadInterfaceState(): void {
	reading = null;
	unread = false;
	for (const key of Object.keys(held)) delete held[key];
}

async function readAgain(): Promise<void> {
	if (reading === null || unread) return;
	try {
		const answer = await api.get<components['schemas']['InterfaceState']>('/settings/interface');
		for (const key of Object.keys(held)) if (!(key in answer.state)) delete held[key];
		for (const [key, value] of Object.entries(answer.state)) held[key] = value;
	} catch {}
}

settingChanges.subscribe(() => void readAgain());

export async function interfaceState(): Promise<Record<string, string>> {
	await recallInterfaceState();
	if (unread) throw new Error("the interface state couldn't be read");
	return { ...held };
}

function remember(key: string, value: string): void {
	held[key] = value;
	void api.put('/settings/interface', { body: { state: { [key]: value } } }).catch(() => {});
}

const CHIP_REMOVE = 'confirm.chip_remove';
const SKIP = 'skip';

export function chipRemoveSkipped(): boolean {
	return valueOf(CHIP_REMOVE) === SKIP;
}

export function skipChipRemoveConfirm(): void {
	remember(CHIP_REMOVE, SKIP);
}

export function askBeforeChipRemove(): void {
	remember(CHIP_REMOVE, '');
}

const FACE_REMOVAL = 'confirm.face_removal';

export function faceRemovalConfirmSkipped(): boolean {
	return valueOf(FACE_REMOVAL) === SKIP;
}

export function skipFaceRemovalConfirm(): void {
	remember(FACE_REMOVAL, SKIP);
}

export function askBeforeFaceRemoval(): void {
	remember(FACE_REMOVAL, '');
}

const RECENT_FOLDERS = 'recent.folders';

export const RECENT_FOLDERS_KEPT = 5;

export function recentFolders(): string[] {
	return valueOf(RECENT_FOLDERS)
		.split(',')
		.filter((id) => id !== '');
}

export function noteFolderUse(folderId: string): void {
	if (folderId === '') return;
	const kept = [folderId, ...recentFolders().filter((id) => id !== folderId)].slice(
		0,
		RECENT_FOLDERS_KEPT
	);
	remember(RECENT_FOLDERS, kept.join(','));
}

const POPOUT_EXPANDED = 'popout.expanded';
const OPEN = 'open';
const SHUT = 'shut';

export function popoutExpanded(): boolean {
	return valueOf(POPOUT_EXPANDED) !== SHUT;
}

export function rememberPopoutExpanded(expanded: boolean): void {
	remember(POPOUT_EXPANDED, expanded ? OPEN : SHUT);
}

const POPOUT_TO_MINI = 'popout.leave_to_mini';
const ON = 'on';
const OFF = 'off';

export function popoutLeavesToMini(): boolean {
	return valueOf(POPOUT_TO_MINI) !== OFF;
}

export function rememberPopoutLeavesToMini(on: boolean): void {
	remember(POPOUT_TO_MINI, on ? ON : OFF);
}

const EXPORT_WAY = 'faces.export_way';

export type ExportWay = 'except' | 'only';

export function exportWay(): ExportWay {
	return valueOf(EXPORT_WAY) === 'only' ? 'only' : 'except';
}

export function rememberExportWay(way: ExportWay): void {
	remember(EXPORT_WAY, way);
}

const PINNED_FILTERS = 'filters.pinned';

const PINNED_BY_WALL = [
	'asset',
	'person',
	'site',
	'tag',
	'collection',
	'photo_set',
	'song',
	'download'
].map((wall) => `${PINNED_FILTERS}.${wall}`);

const listed = (key: string): string[] =>
	valueOf(key)
		.split(',')
		.filter((one) => one !== '');

export function pinnedFilterTypes(): string[] {
	const pinned = listed(PINNED_FILTERS);
	return pinned.length > 0 ? pinned : [...new Set(PINNED_BY_WALL.flatMap(listed))];
}

export function rememberPinnedFilterTypes(keys: readonly string[]): void {
	remember(PINNED_FILTERS, keys.join(','));
	for (const key of PINNED_BY_WALL) if (valueOf(key) !== '') remember(key, '');
}

const THEATER_AUDIO_END = 'theater.audio_side';

export type BarEnd = 'left' | 'right';

export function theaterAudioEnd(): BarEnd {
	return valueOf(THEATER_AUDIO_END) === 'right' ? 'right' : 'left';
}

export function rememberTheaterAudioEnd(end: BarEnd): void {
	remember(THEATER_AUDIO_END, end);
}

const SEEN = 'seen.';

export async function seenFor(tip: string): Promise<string | null> {
	const state = await interfaceState();
	return state[`${SEEN}${tip}`] || null;
}

export function markSeen(tip: string, occasion: string): void {
	remember(`${SEEN}${tip}`, occasion);
}
