/* How a fault in Sift itself is worded, and read back out of whatever a screen kept of it. A leaf:
 * the client words a 500 with it, and the problem line and the toasts find its reference with it. */

/** The shape Sift gives a reference, so one a proxy in front of it wrote is not taken for it. */
const REFERENCE = '[0-9A-HJKMNP-TV-Z]{26}';
const WHOLE = new RegExp(`^${REFERENCE}$`);
const SENTENCE = new RegExp(`Something went wrong in Sift\\. Reference: (${REFERENCE})\\.`);

export function isReference(id: string): boolean {
	return WHOLE.test(id);
}

function referenceSaid(reference: string): string {
	return `Reference: ${reference}.`;
}

/** No "Try again": a fault in Sift is there the next time too. */
export function faultSaid(reference: string): string {
	return `Something went wrong in Sift. ${referenceSaid(reference)}`;
}

export interface Fault {
	said: string;
	/** What the server's log calls it: a search of the log for this finds its line. */
	reference: string;
}

/** The fault in what was caught, or in the sentence a screen kept of it; null for anything else. */
export function faultIn(kept: unknown): Fault | null {
	if (typeof kept === 'string') {
		const reference = SENTENCE.exec(kept)?.[1];
		return reference === undefined ? null : { said: kept, reference };
	}
	return kept instanceof Error && 'reference' in kept && typeof kept.reference === 'string'
		? { said: kept.message, reference: kept.reference }
		: null;
}

/** What follows `ours` where it also says what did succeed, so a fault can't be said in its place:
 * the reference, or nothing for every other failure. */
export function referenceAfter(ours: string, failure: unknown): string {
	const fault = faultIn(failure);
	if (fault === null) return '';
	return `${/[.?!]$/.test(ours) ? '' : '.'} ${referenceSaid(fault.reference)}`;
}

/** A fault's own sentence, or `ours` for every other failure. */
export function faultOr<Words>(failure: unknown, ours: Words): Words | string {
	return faultIn(failure)?.said ?? ours;
}
