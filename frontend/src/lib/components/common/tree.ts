export interface TreeNode {
	id: string;
	label: string;
	count?: number;
	shared?: boolean;
	restricted?: boolean;
	shared_here?: boolean;
	restricted_here?: boolean;
	guests_off?: boolean;
	hidden?: boolean;
	refused?: 'local' | 'swap';
	children?: TreeNode[];
}

export interface FlatNode {
	node: TreeNode;
	level: number;
	expanded: boolean;
	hasChildren: boolean;
}

export function flattenTree(
	nodes: readonly TreeNode[],
	expandedIds: ReadonlySet<string>,
	level = 0
): FlatNode[] {
	const rows: FlatNode[] = [];

	for (const node of nodes) {
		const hasChildren = Boolean(node.children && node.children.length > 0);
		const expanded = hasChildren && expandedIds.has(node.id);

		rows.push({ node, level, expanded, hasChildren });

		if (expanded && node.children) {
			rows.push(...flattenTree(node.children, expandedIds, level + 1));
		}
	}

	return rows;
}
