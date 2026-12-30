// SPDX-License-Identifier: AGPL-3.0-or-later
/* LIVE: nothing moves it (asked again whenever the folders in a sheet change, and not kept) */
/* Whom a rule, or a Move, would bring files into sight for, asked of the server. */

import { api, type ApiPath } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { inChunks } from '$lib/library/bulk';

export type IntoSight = components['schemas']['IntoSightView'];

/** The files a Move is about: some by id, or a kept selection. */
export type MovedFiles =
	| { asset_ids: string[]; location_id?: string }
	| { selection: components['schemas']['SelectionAsked'] };

/** What a sheet is about to do, as the server is asked it. */
export type SightQuestion = { from: string; to: string } | { files: MovedFiles; folder: string };

/** Whether there is anybody the files would come into sight for. */
export function anybody({ yours, someones, guests }: IntoSight): boolean {
	return yours || someones || guests.length > 0;
}

function requests(question: SightQuestion): { path: ApiPath; body: object }[] {
	if ('from' in question) {
		const body = { folder_path: question.from, target_path: question.to };
		return [{ path: '/organize/rules/into-sight', body }];
	}
	const { files, folder } = question;
	const pages: MovedFiles[] =
		'selection' in files
			? [files]
			: inChunks(files.asset_ids).map((asset_ids) => ({ ...files, asset_ids }));
	return pages.map((page) => ({
		path: '/assets/move/into-sight',
		body: { ...page, folder_id: folder }
	}));
}

/** Ask the server, a page of files at a time, and take the pages as one answer. */
export async function intoSight(question: SightQuestion): Promise<IntoSight> {
	const all: IntoSight = { yours: false, someones: false, guests: [] };
	for (const { path, body } of requests(question)) {
		const one = await api.post<IntoSight>(path, { body });
		all.yours ||= one.yours;
		all.someones ||= one.someones;
		all.guests = [...new Set([...all.guests, ...one.guests])];
	}
	return all;
}
