const REFERENCE = '[0-9A-HJKMNP-TV-Z]{26}';
const WHOLE = new RegExp(`^${REFERENCE}$`);
const SENTENCE = new RegExp(`Something went wrong in Sift\\. Reference: (${REFERENCE})\\.`);

export function isReference(id: string): boolean {
	return WHOLE.test(id);
}

function referenceSaid(reference: string): string {
	return `Reference: ${reference}.`;
}

export function faultSaid(reference: string): string {
	return `Something went wrong in Sift. ${referenceSaid(reference)}`;
}

export interface Fault {
	said: string;
	reference: string;
}

export function faultIn(kept: unknown): Fault | null {
	if (typeof kept === 'string') {
		const reference = SENTENCE.exec(kept)?.[1];
		return reference === undefined ? null : { said: kept, reference };
	}
	return kept instanceof Error && 'reference' in kept && typeof kept.reference === 'string'
		? { said: kept.message, reference: kept.reference }
		: null;
}

export function referenceAfter(ours: string, failure: unknown): string {
	const fault = faultIn(failure);
	if (fault === null) return '';
	return `${/[.?!]$/.test(ours) ? '' : '.'} ${referenceSaid(fault.reference)}`;
}

export function faultOr<Words>(failure: unknown, ours: Words): Words | string {
	return faultIn(failure)?.said ?? ours;
}
