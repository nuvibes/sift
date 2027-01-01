import type { components } from '$lib/api/schema';

export type Folder = components['schemas']['FolderView'];

export interface FolderNode {
	id: string;
	label: string;
	shared?: boolean;
	restricted?: boolean;
	shared_here?: boolean;
	restricted_here?: boolean;
	guests_off?: boolean;
	hidden?: boolean;
	refused?: 'local' | 'swap';
	children?: FolderNode[];
}

export function buildTree(folders: readonly Folder[]): FolderNode[] {
	const nodes = new Map<string, FolderNode>();
	for (const folder of folders) {
		nodes.set(folder.id, {
			id: folder.id,
			label: folder.name,
			shared: folder.shared,
			restricted: folder.restricted,
			shared_here: folder.shared_here,
			restricted_here: folder.restricted_here,
			guests_off: folder.guests_off,
			hidden: folder.hidden,
			...(folder.keep_local
				? { refused: 'local' as const }
				: folder.keep_from_swaps
					? { refused: 'swap' as const }
					: {})
		});
	}

	const roots: FolderNode[] = [];
	for (const folder of folders) {
		const node = nodes.get(folder.id);
		if (!node) continue;

		const parent = folder.parent_id === null ? undefined : nodes.get(folder.parent_id);
		if (!parent) {
			roots.push(node);
			continue;
		}
		(parent.children ??= []).push(node);
	}

	return roots;
}
