import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { place, type ToastWords } from '$lib/components/common/toast-pieces';
import type { PickChoice } from '$lib/components/common/verbs';

export type Weighed = components['schemas']['MergeWeighed'];

type SongsWeighed = components['schemas']['SongsMerged'];

export interface MergeSubject extends PickChoice {
	files?: number;
}

export type MergeableKind = 'person' | 'site' | 'song';

type Ask = (ids: string[], into: string) => Promise<Weighed | SongsWeighed>;

const WEIGH: Record<MergeableKind, Ask> = {
	person: (people, into) => api.post('/people/weigh-merge', { body: { people, into } }),
	site: (sites, into) => api.post('/sites/weigh-merge', { body: { sites, into } }),
	song: (songs, into) => api.post('/songs/weigh-merge', { body: { songs, into } })
};

const MERGE: Record<MergeableKind, Ask> = {
	person: (people, into) => api.post('/people/merge', { body: { people, into } }),
	site: (sites, into) => api.post('/sites/merge', { body: { sites, into } }),
	song: (songs, into) => api.post('/songs/merge', { body: { songs, into } })
};

function asWeighed(kind: MergeableKind, answer: Weighed | SongsWeighed): Weighed {
	if (kind !== 'song') return answer as Weighed;
	const song = answer as SongsWeighed;
	return {
		into_name: song.into_name,
		from_name: song.from_names.join(', '),
		files: song.files,
		aliases: 0,
		aliases_named: [],
		children: 0,
		children_named: [],
		faces: 0,
		faces_from: [],
		facts: 0,
		filled: [],
		links: 0,
		links_named: [],
		usernames: 0,
		usernames_named: [],
		hidden_by: null,
		name_held: false,
		job_id: song.job_id
	};
}

export function hidesWords(weighed: Weighed): string | null {
	if (!weighed.hidden_by) return null;
	return `${weighed.into_name} will be hidden, because ${weighed.hidden_by} is hidden`;
}

function said(error: unknown): string {
	return error instanceof ApiError && error.detail
		? error.detail
		: "The merge didn't work. Try again.";
}

export async function weighSeveral(
	kind: MergeableKind,
	ids: string[],
	into: string
): Promise<Weighed> {
	return asWeighed(kind, await WEIGH[kind](ids, into));
}

const startsLater = (into: string) =>
	`Merging into ${into} starts once Sift has checked the database`;

export function stillMerging(into: string, checking = false): string {
	return checking ? startsLater(into) : `Sift is still merging files into ${into}`;
}

export function begunWords(merged: Weighed, checking = false): ToastWords | null {
	if (!merged.job_id) return null;
	const { into_name: into } = merged;
	return [
		`${checking ? startsLater(into) : `Merging into ${into}`}. Open `,
		place('Activity', '/settings/tasks?show=now'),
		' to follow it.'
	];
}

export async function mergeSeveral(
	kind: MergeableKind,
	ids: string[],
	into: string
): Promise<Weighed> {
	return asWeighed(kind, await MERGE[kind](ids, into));
}

export function problemFrom(error: unknown): string {
	return said(error);
}
