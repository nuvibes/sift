// SPDX-License-Identifier: AGPL-3.0-or-later

import { counted, filesSaid, SIZE_SEPARATOR } from '$lib/entity/entity-counts';
import { dimensions, length, size } from '$lib/library/facts';
import { sayDuration } from '$lib/shell/duration';
import { NOT_ENOUGH_TO_SAY, sayWindow } from '$lib/shell/when';
import type { IconName } from '$lib/design/icons';
import { LABELS } from '$lib/components/common/Badge.svelte';
import { pageOf } from '$lib/entity/related.svelte';
import { inFours } from './swap';
import type {
	GroupKind,
	GroupState,
	Learns,
	ManifestFile,
	ManifestGroup,
	RefusedFile
} from './wire';

const GROUP_ORDER: readonly GroupKind[] = [
	'person',
	'site',
	'collection',
	'photo_set',
	'songs',
	'loose'
];

const KINDS: Record<GroupKind, { icon: IconName; one: string; many: string }> = {
	person: { icon: 'person', one: 'Person', many: 'People' },
	site: { icon: 'public', one: 'Site', many: 'Sites' },
	collection: { icon: 'box', one: 'Collection', many: 'Collections' },
	photo_set: { icon: 'photo_library', one: 'Photo Set', many: 'Photo Sets' },
	songs: { icon: 'music_note_2', one: 'Songs', many: 'Songs' },
	loose: { icon: 'article', one: 'Other files', many: 'Other files' }
};

export function kindIcon(kind: GroupKind): IconName {
	return KINDS[kind].icon;
}

export function inFilingOrder(groups: readonly ManifestGroup[]): ManifestGroup[] {
	return GROUP_ORDER.flatMap((kind) => groups.filter((one) => one.kind === kind));
}

export function groupName(group: Pick<ManifestGroup, 'kind' | 'name'>): string {
	return group.name ?? KINDS[group.kind].one;
}

export function groupContext(group: ManifestGroup): string {
	const parts: string[] = [];
	if (group.kind === 'person') {
		if (group.match_name) {
			const by =
				group.matched_by === 'alias'
					? ', by another name'
					: group.matched_by === 'box'
						? ', by stash-box ID'
						: '';
			parts.push(`Matches your ${group.match_name}${by}`);
		} else if (group.have !== null) {
			parts.push('New to your library');
		}
	} else if (group.kind === 'site') {
		parts.push('Site');
		if (group.usernames > 0)
			parts.push(counted(group.usernames) + plural(group.usernames, ' Username', ' Usernames'));
	} else if (group.kind === 'collection' || group.kind === 'photo_set') {
		parts.push(KINDS[group.kind].one);
	}
	if (group.faces > 0) parts.push(counted(group.faces) + plural(group.faces, ' face', ' faces'));
	return parts.join(SIZE_SEPARATOR);
}

function plural(count: number, one: string, many: string): string {
	return count === 1 ? one : many;
}

export function filesAndBytes(files: number, bytes: number): string {
	const weight = size(bytes);
	return weight ? `${filesSaid(files)}${SIZE_SEPARATOR}${weight}` : filesSaid(files);
}

export function leftOutWords(group: ManifestGroup): string {
	const mark = group.left_out === 'local' ? 'Kept local' : "Don't swap";
	return group.files > 0 ? `${mark}${SIZE_SEPARATOR}${filesSaid(group.files)} not offered` : mark;
}

export function haveWords(group: ManifestGroup): string | null {
	if (group.have === null) return null;
	return `You have ${counted(group.have)}${SIZE_SEPARATOR}${counted(group.to_take)} to take`;
}

export function afterNumber(group: ManifestGroup, taking: boolean): string | null {
	if (group.have === null) return null;
	const after = taking ? group.have + group.to_take : group.have;
	return `${counted(group.have)} \u2192 ${counted(after)}`;
}

export function stateOf(group: ManifestGroup, ticked: boolean | null): GroupState {
	if (group.left_out) return 'left_out';
	if (ticked === null) return group.state;
	if (group.to_take === 0 && group.files > 0) return 'held';
	return ticked ? 'taking' : 'skipped';
}

type Pill = 'queued' | 'running' | 'done' | 'canceled' | 'failed' | 'skipped';

export function pillOf(state: GroupState, group: ManifestGroup): { tone: Pill; word: string } {
	switch (state) {
		case 'offered':
		case 'taking':
		case 'waiting':
			return { tone: 'queued', word: LABELS.queued };
		case 'crossing':
			return {
				tone: 'running',
				word: `${counted(group.done)} of ${counted(group.to_take || group.files)}`
			};
		case 'landed':
		case 'sent':
			return { tone: 'done', word: LABELS.done };
		case 'skipped':
			return { tone: 'skipped', word: LABELS.skipped };
		case 'held':
			return { tone: 'canceled', word: 'Already in library' };
		case 'left_out':
			return { tone: 'failed', word: group.left_out === 'local' ? 'Kept local' : "Don't swap" };
	}
}

export function fileFacts(file: ManifestFile): string {
	const shape = length(file.duration_ms) ?? dimensions(file.width, file.height);
	return [file.kind, size(file.size), shape].filter(Boolean).join(SIZE_SEPARATOR);
}

export function heldFileWords(held: ManifestFile['held']): string | null {
	if (held === 'same') return 'You already have this file';
	if (held === 'look') return 'You have a file that looks the same';
	return null;
}

export const HELD_SEEN =
	"The other person can tell which of these files you already have, because Sift doesn't download them again.";

export function uncomparedWords(files: number | undefined): string | null {
	if (!files) return null;
	const why =
		files === 1
			? "because the file doesn't have a fingerprint"
			: "because the files don't have fingerprints";
	return `Sift couldn't compare ${filesSaid(files)}, ${why}, so you may already have similar ones.`;
}

export function heldWords(same: number, look: number): string | null {
	if (same + look === 0) return null;
	const have =
		same > 0
			? `You already have ${counted(same)} identical ${plural(same, 'file', 'files')}, so Sift won't receive ${plural(same, 'it', 'them')} again.`
			: '';
	const looks =
		look > 0
			? `${counted(look)} of these files ${plural(look, 'looks like one', 'look like ones')} you already have. Select a file to receive it anyway.`
			: '';
	return [have, looks].filter(Boolean).join(' ');
}

export function kindsWords(groups: readonly ManifestGroup[]): string {
	const going = groups.filter((one) => !one.left_out);
	return GROUP_ORDER.filter((kind) => kind !== 'songs' && kind !== 'loose')
		.map((kind) => {
			const n = going.filter((one) => one.kind === kind).length;
			if (n === 0) return '';
			return `${counted(n)} ${n === 1 ? KINDS[kind].one : KINDS[kind].many}`;
		})
		.filter(Boolean)
		.join(', ');
}

export function joined(...parts: (string | null | undefined)[]): string {
	return parts.filter(Boolean).join(SIZE_SEPARATOR);
}

export function oneThing(groups: readonly ManifestGroup[]): ManifestGroup | null {
	const going = groups.filter((one) => !one.left_out);
	return groups.length === 1 && going.length === 1 ? going[0] : null;
}

function timeAt(bytes: number, rateBps: number | null | undefined): string | null {
	if (!rateBps || rateBps <= 0 || bytes <= 0) return null;
	const seconds = (bytes * 8) / rateBps;
	const said = sayWindow(seconds, seconds);
	return said === NOT_ENOUGH_TO_SAY ? null : said;
}

export function throughWords(
	bytes: number,
	rateBps: number | null | undefined,
	tunnel: string | null
): string | null {
	const time = timeAt(bytes, rateBps);
	if (!time) return null;
	return tunnel ? `${time} through ${tunnel}` : time;
}

export const LEARNS_SENTENCE =
	'The other person receives these names, aliases, Sites and usernames, and the number of faces for each Person. They never receive file paths, ratings, notes or History.';

export function learnsCounts(learns: Learns | null | undefined): string | null {
	if (!learns) return null;
	const parts = [
		learns.people > 0 ? `${counted(learns.people)} ${plural(learns.people, 'name', 'names')}` : '',
		learns.aliases > 0
			? `${counted(learns.aliases)} ${plural(learns.aliases, 'alias', 'aliases')}`
			: '',
		learns.sites > 0 ? `${counted(learns.sites)} ${plural(learns.sites, 'Site', 'Sites')}` : '',
		learns.usernames > 0
			? `${counted(learns.usernames)} ${plural(learns.usernames, 'Username', 'Usernames')}`
			: '',
		learns.faces > 0 ? `${counted(learns.faces)} ${plural(learns.faces, 'face', 'faces')}` : ''
	].filter(Boolean);
	return parts.length > 0 ? parts.join(SIZE_SEPARATOR) : null;
}

const UNDER_A_MINUTE = sayDuration(0);

function overAMinute(seconds: number): string | null {
	const said = sayDuration(seconds);
	return said === null || said === UNDER_A_MINUTE ? null : said;
}

export function elapsedWords(since: number | null | undefined, now: number): string | null {
	if (!since) return null;
	const gone = overAMinute(now - since);
	return `${gone ?? UNDER_A_MINUTE} so far`.replace(/^./, (first) => first.toUpperCase());
}

export function goodForWords(expires: number | null | undefined, now: number): string | null {
	if (!expires) return null;
	if (expires <= now) return 'The token expired.';
	const left = overAMinute(expires - now);
	return left ? `The token expires in ${left}.` : 'The token is about to expire.';
}

export function rejoinWords(
	until: number | null | undefined,
	now: number,
	role: 'host' | 'guest' | string
): string | null {
	if (!until || until <= now) return null;
	const left = overAMinute(until - now);
	const time = left ? `another ${left}` : UNDER_A_MINUTE;
	return role === 'host'
		? `The other person can reconnect for ${time}.`
		: `You can reconnect for ${time}.`;
}

export function swappedBeforeWords(count: number | null | undefined): string | null {
	if (count === null || count === undefined) return null;
	if (count === 0) return "You haven't swapped with the other person's device before.";
	if (count === 1) return "You've swapped with the other person's device once before.";
	return `You've swapped with the other person's device ${counted(count)} times before.`;
}

export function deviceWords(
	name: string | null | undefined,
	id: string | null | undefined
): string | null {
	if (!id) return name ?? null;
	return name ? `${name} (${inFours(id)})` : inFours(id);
}

export function reachingWords(device: string | null, tunnel: string | null | undefined): string {
	const whom = device ?? 'the other person';
	return tunnel ? `Connecting to ${whom} through ${tunnel}` : `Connecting to ${whom}`;
}

export function rateWords(
	rateBps: number | null | undefined,
	streams: number | null | undefined
): string | null {
	if (!rateBps || rateBps <= 0) return null;
	const perSecond = `${size(rateBps / 8)}/s`;
	return streams && streams > 0
		? `${perSecond} on ${counted(streams)} ${plural(streams, 'stream', 'streams')}`
		: perSecond;
}

export function refusedWords(reason: RefusedFile['reason']): string {
	if (reason === 'landing') return "Sift couldn't add this file to your library.";
	if (reason === 'strip')
		return "Sift didn't add this file, because it couldn't remove its GPS location.";
	return "Sift didn't add this file, because it doesn't match the one the other person offered.";
}

export function retryWords(seconds: number): string {
	if (seconds <= 0) return 'Trying again';
	return `Trying again after ${counted(seconds)} ${plural(seconds, 'second', 'seconds')}`;
}

export function secondsTo(at: number | null | undefined, now: number): number | null {
	if (!at) return null;
	return Math.max(0, Math.ceil(at - now));
}

export function landedHref(group: ManifestGroup): string | null {
	if (!group.local_id) return null;
	if (group.kind === 'person' || group.kind === 'site') return pageOf(group.kind, group.local_id);
	return null;
}
