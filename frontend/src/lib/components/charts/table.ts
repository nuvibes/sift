export interface TableRow {
	label: string;
	cells: readonly string[];
}

const flat = (cell: string) => cell.replace(/[\t\r\n]+/g, ' ');

export function tableText(
	heads: readonly string[],
	rows: readonly TableRow[],
	ranked = false
): string {
	const lines = [
		heads,
		...rows.map((row, index) => [...(ranked ? [String(index + 1)] : []), row.label, ...row.cells])
	];
	return lines.map((cells) => cells.map(flat).join('\t')).join('\n');
}
