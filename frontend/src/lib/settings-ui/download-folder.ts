// SPDX-License-Identifier: AGPL-3.0-or-later

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export interface RootAt {
	id: string;
	path: string;
}

export type FolderAt = Pick<
	components['schemas']['FolderDetail'],
	'id' | 'root_id' | 'parent_id' | 'name'
>;

type Placement =
	| { kind: 'folder'; id: string }
	| { kind: 'inside'; parentId: string; make: string[] }
	| { kind: 'outside' };

export interface FolderSteps {
	roots(): Promise<RootAt[]>;
	folders(): Promise<FolderAt[]>;
	grant(path: string): Promise<void>;
	addRoot(path: string): Promise<void>;
	makeFolder(parentId: string, name: string): Promise<FolderAt>;
}

const NOT_FOUND_AFTER_ADDING =
	"Sift added that folder but couldn't select it. Choose it from the list instead.";

function segments(path: string): string[] {
	return path
		.trim()
		.split(/[\\/]+/)
		.filter(Boolean);
}

function foldsCase(path: string): boolean {
	return /^[A-Za-z]:/.test(path.trim()) || path.trim().startsWith('\\\\');
}

function same(one: string, other: string, fold: boolean): boolean {
	return fold ? one.toLowerCase() === other.toLowerCase() : one === other;
}

export function placeIn(path: string, roots: RootAt[], folders: FolderAt[]): Placement {
	const wanted = segments(path);
	const fold = foldsCase(path);
	const deepestFirst = [...roots].sort(
		(one, other) => segments(other.path).length - segments(one.path).length
	);
	for (const root of deepestFirst) {
		const base = segments(root.path);
		if (base.length > wanted.length) continue;
		if (!base.every((name, at) => same(name, wanted[at], fold))) continue;
		let parent = folders.find((one) => one.root_id === root.id && one.parent_id === null);
		if (!parent) continue;
		const rest = wanted.slice(base.length);
		let found = 0;
		for (const name of rest) {
			const at: string = parent.id;
			const child = folders.find(
				(one) => one.root_id === root.id && one.parent_id === at && same(one.name, name, fold)
			);
			if (!child) break;
			parent = child;
			found += 1;
		}
		if (found === rest.length) return { kind: 'folder', id: parent.id };
		return { kind: 'inside', parentId: parent.id, make: rest.slice(found) };
	}
	return { kind: 'outside' };
}

export async function folderFor(path: string, steps: FolderSteps): Promise<string> {
	let place = placeIn(path, await steps.roots(), await steps.folders());
	if (place.kind === 'outside') {
		await steps.grant(path);
		await steps.addRoot(path);
		place = placeIn(path, await steps.roots(), await steps.folders());
		if (place.kind === 'outside') throw new Error(NOT_FOUND_AFTER_ADDING);
	}
	if (place.kind === 'folder') return place.id;
	let parent = place.parentId;
	for (const name of place.make) parent = (await steps.makeFolder(parent, name)).id;
	return parent;
}

type RootsView = components['schemas']['RootsView'];
type FoldersView = components['schemas']['FoldersView'];
type FolderView = components['schemas']['FolderView'];

export const LIBRARY_STEPS: FolderSteps = {
	roots: async () => (await api.get<RootsView>('/library/roots')).roots,
	folders: async () => (await api.get<FoldersView>('/library/folders')).folders,
	grant: async (path) => {
		try {
			await api.post('/library/grants', { body: { path } });
		} catch {}
	},
	addRoot: async (path) => {
		await api.post('/library/roots', { body: { abs_path: path, scan: true } });
	},
	makeFolder: async (parentId, name) =>
		await api.post<FolderView>('/library/folders/placed', { body: { parent_id: parentId, name } })
};
