// SPDX-License-Identifier: AGPL-3.0-or-later
/* A fault's words and the finding of its reference are one pair: what one makes, the other finds. */
import { describe, expect, it } from 'vitest';
import { ApiError } from './client';
import { faultIn, faultSaid, isReference, referenceAfter } from './fault';

const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
const SAID = faultSaid(REFERENCE);
const fault = new ApiError(500, SAID, SAID, undefined, false, false, undefined, REFERENCE);

/** The reference a person would read out of a sentence. */
const readIn = (sentence: string) => /Reference: (\S+)\.$/.exec(sentence)?.[1];

it('finds in a sentence the reference it was made with', () => {
	expect(isReference(REFERENCE)).toBe(true);
	expect(faultIn(SAID)).toEqual({ said: SAID, reference: REFERENCE });
	expect(readIn(SAID)).toBe(REFERENCE);
});

describe('the reference after words that stay', () => {
	it('is the one found in the failure, said as the whole sentence says it', () => {
		const said = `Harbor was added${referenceAfter('Harbor was added', fault)}`;
		expect(said).toBe(`Harbor was added. Reference: ${REFERENCE}.`);
		expect(readIn(said)).toBe(faultIn(fault)?.reference);
		expect(SAID.endsWith(referenceAfter('One.', fault))).toBe(true);
	});

	it.each(['One.', 'One?', 'One!'])('adds no second mark after %s', (ours) => {
		expect(referenceAfter(ours, fault)).toBe(` Reference: ${REFERENCE}.`);
	});

	it('is nothing for any other failure', () => {
		for (const other of [undefined, null, new Error('no'), new ApiError(503, 'Busy.')])
			expect(referenceAfter('Harbor was added', other)).toBe('');
	});
});
