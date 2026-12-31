// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, it } from 'vitest';

import { withinSentence } from './within-sentence';

it.each([
	['Files gone from disk', 'files gone from disk'],
	['Faces Sift learned from', 'faces Sift learned from'],
	['Smart Search data from an old model', 'Smart Search data from an old model'],
	['Tags', 'Tags'],
	['Site code', 'Site code'],
	['Tagged by hand', 'tagged by hand'],
	['', '']
])('%s reads as "%s" inside a sentence', (label, said) => {
	expect(withinSentence(label)).toBe(said);
});
