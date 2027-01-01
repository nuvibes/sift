import { api, ApiError } from '$lib/api/client';
import { dayOf } from '$lib/shell/when';
import { afterWords, madeIcon, madeLabel } from '$lib/components/shell/facet-labels';
import type { IconName } from '$lib/design/icons';
import type { BoxAnswer, FoundRecord } from '$lib/settings-ui/stash-boxes.svelte';
import type { components } from '$lib/api/schema';

export type LinkSubject = 'person' | 'site' | 'tag';

export type StashBoxLink = components['schemas']['sift__slices__stash_boxes__models__LinkView'];

function said(error: unknown): string {
	return error instanceof ApiError && error.detail
		? error.detail
		: "Sift couldn't connect to the stash-box. Try again.";
}

export type Maker = components['schemas']['MadeBy'];

type StashBoxSources = { links: StashBoxLink[]; madeBy: Maker | null };

export function madeBySaid(made: Maker): string {
	if (made.kind === 'stash_box') return `Created by ${made.box_name ?? 'a stash-box'}`;
	if (made.kind === 'you') return 'Created by you';
	if (made.kind === 'another_user') return `Created by ${made.user_name ?? 'another user'}`;
	if (made.kind !== 'sift') return 'Created before Sift recorded this';
	if (!made.via) return 'Created by Sift';
	return `Created by ${afterWords(madeLabel(made.via, made.act)).replace(': ', ', ')}`;
}

export function madeByGlyph(made: Maker): IconName | undefined {
	if (made.kind !== 'sift' || !made.via) return undefined;
	return madeIcon(made.via, made.act);
}

export async function sourcesOf(subject: LinkSubject, id: string): Promise<StashBoxSources> {
	try {
		const answer = await api.get<components['schemas']['LinkList']>(
			`/stash-boxes/links/${subject}/${id}`
		);
		return { links: answer.links, madeBy: answer.made_by ?? null };
	} catch {
		return { links: [], madeBy: null };
	}
}

export async function linksOf(subject: LinkSubject, id: string): Promise<StashBoxLink[]> {
	return (await sourcesOf(subject, id)).links;
}

type MakerSubject = LinkSubject | 'collection' | 'photo_set' | 'song';

export async function makerOf(subject: MakerSubject, id: string): Promise<Maker | null> {
	if (subject === 'person' || subject === 'site' || subject === 'tag') {
		return (await sourcesOf(subject, id)).madeBy;
	}
	try {
		if (subject === 'collection') return await api.get<Maker | null>(`/collections/${id}/made-by`);
		if (subject === 'song') return await api.get<Maker | null>(`/songs/${id}/made-by`);
		return await api.get<Maker | null>(`/photo-sets/${id}/made-by`);
	} catch {
		return null;
	}
}

export function siteIconAddress(slug: string): string {
	return `/api/sites/icons/${slug}`;
}

export function chooserPicture(found: { icon_slug?: string | null; image_url?: string | null }): {
	src: string | null;
	instead: string | null;
} {
	if (found.icon_slug) {
		return { src: siteIconAddress(found.icon_slug), instead: found.image_url ?? null };
	}
	return { src: found.image_url ?? null, instead: null };
}

export async function search(
	subject: LinkSubject,
	term: string,
	about?: string
): Promise<BoxAnswer[]> {
	const answer = await api.get<components['schemas']['LookUpResult']>(
		`/stash-boxes/search/${subject}`,
		{
			query: about ? { term, about } : { term }
		}
	);
	return answer.answers;
}

export async function link(
	subject: LinkSubject,
	id: string,
	boxId: string,
	remoteId: string
): Promise<StashBoxLink> {
	return await api.put<StashBoxLink>(`/stash-boxes/links/${subject}/${id}/${boxId}`, {
		body: { remote_id: remoteId }
	});
}

export async function refresh(
	subject: LinkSubject,
	id: string,
	boxId: string
): Promise<StashBoxLink> {
	return await api.post<StashBoxLink>(`/stash-boxes/links/${subject}/${id}/${boxId}/refresh`, {});
}

export async function forgetLink(subject: LinkSubject, id: string, boxId: string): Promise<void> {
	await api.del(`/stash-boxes/links/${subject}/${id}/${boxId}`);
}

export async function keepPicture(subject: LinkSubject, id: string, boxId: string): Promise<void> {
	await api.post(`/stash-boxes/${boxId}/picture/keep`, {
		body: { subject, local_id: id }
	});
}

export function problemFrom(error: unknown): string {
	return said(error);
}

export function givenBy(links: readonly StashBoxLink[]): Record<string, string> {
	const said: Record<string, string> = {};
	for (const one of links) {
		for (const key of one.gave ?? []) {
			said[key] ??= `From ${one.box_name}, fetched ${dayOf(one.fetched_at)}`;
		}
	}
	return said;
}
