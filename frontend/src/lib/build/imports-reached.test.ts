/** What a page reaches through its imports, as the gates that ask "is this drawn there" read it. */

import { describe, expect, it } from 'vitest';

import { reached } from '../../../scripts/lib/imports.js';

const PAGE = 'routes/+page.svelte';
const OWN = 'routes/tags/+page.svelte';
const PART = 'lib/components/common/Loading.svelte';

/** A tree of the given sources; the files named are real, since an import is looked up on disk. */
const over = (files: Record<string, string>) => (path: string) => files[path] ?? '';

describe('what a page reaches', () => {
	it('follows a file of its own to the shared part that file draws', () => {
		const read = over({
			[PAGE]: "import Own from './tags/+page.svelte';",
			[OWN]: "import Loading from '$lib/components/common/Loading.svelte';"
		});
		expect([...reached(PAGE, read)]).toEqual([PAGE, OWN, PART]);
	});

	it('stops as many imports away as it is told', () => {
		const read = over({
			[PAGE]: "import Own from './tags/+page.svelte';",
			[OWN]: "import Loading from '$lib/components/common/Loading.svelte'; "
		});
		expect(reached(PAGE, read, 1).has(PART)).toBe(false);
	});

	it('never reaches a file that is not there', () => {
		const read = over({ [PAGE]: "import Gone from './tags/Gone.svelte'; import x from 'svelte';" });
		expect([...reached(PAGE, read)]).toEqual([PAGE]);
	});
});
