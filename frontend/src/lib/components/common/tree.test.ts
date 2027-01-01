import { describe, expect, it } from 'vitest';
import { flattenTree, type TreeNode } from './tree';

const tree: TreeNode[] = [
	{
		id: 'videos',
		label: 'Videos',
		children: [
			{ id: 'holiday', label: 'Holiday', count: 12 },
			{ id: 'archive', label: 'Archive', children: [{ id: 'old', label: 'Old', count: 3 }] }
		]
	},
	{ id: 'photos', label: 'Photos', count: 40 }
];

const ids = (rows: ReturnType<typeof flattenTree>) => rows.map((row) => row.node.id);

describe('with everything collapsed', () => {
	it('only the roots are rows', () => {
		expect(ids(flattenTree(tree, new Set()))).toEqual(['videos', 'photos']);
	});

	it('a folder with children says it has them, and that it is closed', () => {
		const [videos, photos] = flattenTree(tree, new Set());

		expect(videos.hasChildren).toBe(true);
		expect(videos.expanded).toBe(false);
		expect(photos.hasChildren).toBe(false);
	});
});

describe('with a folder open', () => {
	it('its children become rows, directly under it', () => {
		expect(ids(flattenTree(tree, new Set(['videos'])))).toEqual([
			'videos',
			'holiday',
			'archive',
			'photos'
		]);
	});

	it('a grandchild stays hidden while its own parent is closed', () => {
		expect(ids(flattenTree(tree, new Set(['archive'])))).toEqual(['videos', 'photos']);
	});

	it('opens all the way down when the whole path is open', () => {
		expect(ids(flattenTree(tree, new Set(['videos', 'archive'])))).toEqual([
			'videos',
			'holiday',
			'archive',
			'old',
			'photos'
		]);
	});
});

describe('depth', () => {
	it('counts from zero at the roots', () => {
		const rows = flattenTree(tree, new Set(['videos', 'archive']));
		const levels = Object.fromEntries(rows.map((row) => [row.node.id, row.level]));

		expect(levels).toEqual({ videos: 0, holiday: 1, archive: 1, old: 2, photos: 0 });
	});
});

describe('an empty children array', () => {
	it('is not a folder with children', () => {
		const [row] = flattenTree([{ id: 'empty', label: 'Empty', children: [] }], new Set(['empty']));

		expect(row.hasChildren).toBe(false);
		expect(row.expanded).toBe(false);
	});
});
