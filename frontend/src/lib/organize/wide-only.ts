import { DUPLICATES, TO_NAME } from './addresses';

export const COPIES = 'copies';
export const WAS_UNIDENTIFIED = 'unidentified';
export const WAS_TO_CHECK = 'to-check';
export const WAS_IGNORED = 'ignored';
export const WAS_DISCARDED: ReadonlySet<string> = new Set([
	WAS_IGNORED,
	'ignored-faces',
	'discarded-faces'
]);

const WIDE_ONLY: ReadonlySet<string> = new Set([
	DUPLICATES,
	COPIES,
	TO_NAME,
	WAS_UNIDENTIFIED,
	...WAS_DISCARDED,
	WAS_TO_CHECK
]);

export function needsWiderWindow(queue: string): boolean {
	return WIDE_ONLY.has(queue);
}
