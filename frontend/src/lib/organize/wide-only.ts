/* The queues a phone's width does not draw. Apart from the registry, which imports every panel, so
 * the header those panels draw can ask it too. */

import { DUPLICATES, TO_NAME } from './addresses';

export const COPIES = 'copies';
/* Older names for the faces queues. */
export const WAS_UNIDENTIFIED = 'unidentified';
/* And the one list the faces queues were once folded into, which the tabs replace. */
export const WAS_TO_CHECK = 'to-check';
/* The discarded groups' own tab, now a chip of Unnamed faces, by its older names. */
export const WAS_IGNORED = 'ignored';
export const WAS_DISCARDED: ReadonlySet<string> = new Set([
	WAS_IGNORED,
	'ignored-faces',
	'discarded-faces'
]);

/** THE CONTACT SHEETS: the queues whose work is deciding about a whole group side by side. */
const WIDE_ONLY: ReadonlySet<string> = new Set([
	DUPLICATES,
	COPIES,
	TO_NAME,
	WAS_UNIDENTIFIED,
	...WAS_DISCARDED,
	WAS_TO_CHECK
]);

/** Whether a queue (or one item of it) is a contact sheet, which a phone's width does not draw. */
export function needsWiderWindow(queue: string): boolean {
	return WIDE_ONLY.has(queue);
}
