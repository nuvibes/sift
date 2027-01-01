import { api, ApiError, type ApiPath } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { place, type ToastWords } from '$lib/components/common/toast-pieces';
import type { PickChoice } from '$lib/components/common/verbs';

export type Weighed = components['schemas']['MergeWeighed'];

type SongsWeighed = components['schemas']['SongsMerged'];

export interface MergeSubject extends PickChoice {
	files?: number;
}

export type MergeableKind = 'person' | 'site' | 'song';

interface Address {
	weigh: ApiPath;
	merge: ApiPath;
	field: 'people' | 'sites' | 'songs';
}

const ADDRESS: Record<MergeableKind, Address> = {
	person: {
		weigh: '/people/weigh-merge',
		merge: '/people/merge',
		field: 'people'
	},
	site: {
		weigh: '/sites/weigh-merge',
		merge: '/sites/merge',
		field: 'sites'
	},
	song: {
		weigh: '/songs/weigh-merge',
		merge: '/songs/merge',
		field: 'songs'
	}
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
	const { weigh, field } = ADDRESS[kind];
	return asWeighed(kind, await api.post<Weighed>(weigh, { body: { [field]: ids, into } }));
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
	const { merge, field } = ADDRESS[kind];
	return asWeighed(kind, await api.post<Weighed>(merge, { body: { [field]: ids, into } }));
}

export function problemFrom(error: unknown): string {
	return said(error);
}
