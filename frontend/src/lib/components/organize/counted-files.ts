import type { GroupFile, Marked } from '$lib/settings-ui/maintenance-state.svelte';

export const eachOnce = (files: GroupFile[]): GroupFile[] => [
	...new Map(files.map((one) => [one.id, one] as const)).values()
];

export const keptIn = (marked: Marked[]): GroupFile[] =>
	eachOnce(marked.flatMap(({ group, keep }) => group.files.filter((one) => one.id === keep)));
