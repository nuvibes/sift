import type { GroupFile, Marked } from '$lib/settings-ui/maintenance-state.svelte';

/** A GIF is grouped twice, once by each method, so a page can hold one file in two groups. */
export const eachOnce = (files: GroupFile[]): GroupFile[] => [
	...new Map(files.map((one) => [one.id, one] as const)).values()
];

/** The files confirming these groups would keep. */
export const keptIn = (marked: Marked[]): GroupFile[] =>
	eachOnce(marked.flatMap(({ group, keep }) => group.files.filter((one) => one.id === keep)));
