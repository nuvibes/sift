import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import Problem from './Problem.svelte';

/*
 * The line a screen shows when something failed, and the rule that keeps there being one of it.
 *
 * The announcement is the part worth a test. Written out per screen it would come out as an
 * interrupting alert on some screens and a silent status on others, so whether somebody using a
 * screen reader was told about a failure at all would depend on which screen they were on. Nothing
 * on either screen would look wrong.
 */

let host: HTMLElement;

afterEach(() => {
	host?.remove();
	session.viewer = undefined;
});

function render(message: string | null | undefined, failure?: unknown) {
	host = document.createElement('div');
	document.body.append(host);
	mount(Problem, { target: host, props: reactiveProps({ message, failure }) as never });
	flushSync();
	return host.querySelector('p');
}

describe('what it says and how it says it', () => {
	it('shows the sentence it was given', () => {
		expect(render('The folders could not be loaded.')?.textContent).toBe(
			'The folders could not be loaded.'
		);
	});

	it('interrupts, every time', () => {
		expect(render('That could not be saved.')?.getAttribute('role')).toBe('alert');
	});

	it('draws nothing when there is nothing wrong', () => {
		// So a caller hands it whatever its state holds. A guard written at every call site is a
		// guard somebody eventually writes differently.
		expect(render(null)).toBeNull();
		expect(render(undefined)).toBeNull();
		expect(render('')).toBeNull();
	});
});

describe('a fault in Sift itself, which its log can explain', () => {
	const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
	const OWN = "Folders couldn't be loaded. Try again in a moment.";
	const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;
	const fault = () =>
		new ApiError(500, SAID, undefined, undefined, false, false, undefined, REFERENCE);
	const signedInAs = (role: Viewer['role']) => (session.viewer = { id: 'u1', role } as Viewer);

	it('gives an admin the reference and a way to its line in the log', () => {
		signedInAs('admin');
		const line = render(OWN, fault());

		// A sentence with its full stop, a space, then the link: never tight against the reference.
		expect(line?.textContent?.trim()).toBe(`${SAID} Open the log`);
		expect(line?.getAttribute('role')).toBe('alert');
		expect(line?.querySelector('a')?.getAttribute('href')).toBe(
			`/settings/tasks?show=log&find=${REFERENCE}#activity.log.lines`
		);
	});

	it('gives a guest the reference and no door they cannot open', () => {
		signedInAs('guest');
		const line = render(OWN, fault());

		expect(words(line)).toBe(SAID);
		expect(line?.querySelector('a')).toBeNull();
	});

	it("keeps the screen's own sentence for every other failure", () => {
		signedInAs('admin');
		for (const other of [undefined, null, new Error('no'), new ApiError(503, 'Busy.')]) {
			const line = render(OWN, other);
			expect(words(line)).toBe(OWN);
			expect(line?.querySelector('a')).toBeNull();
			host.remove();
		}
	});

	it('finds the reference in the sentence where a screen kept only that', () => {
		signedInAs('admin');
		const line = render(SAID);

		expect(words(line)).toBe(`${SAID} Open the log`);
		expect(line?.querySelector('a')?.getAttribute('href')).toContain(`find=${REFERENCE}`);
	});

	it('draws nothing for a failure the screen no longer shows', () => {
		signedInAs('admin');
		expect(render(null, fault())).toBeNull();
	});
});

/** The whole of `src`, resolved from this file rather than from the working directory. */
const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const THE_ONE = 'lib/components/common/Problem.svelte';

function everyMarkupFile(dir: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(dir)) {
		if (entry === 'node_modules') continue;
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) found.push(...everyMarkupFile(path));
		else if (entry.endsWith('.svelte')) found.push(path);
	}
	return found;
}

describe('one word for it, and one way of announcing it', () => {
	const files = everyMarkupFile(SOURCE).map((path) => ({
		where: relative(SOURCE, path).split('\\').join('/'),
		source: readFileSync(path, 'utf8')
	}));

	it('surveys the interface rather than an empty tree', () => {
		expect(files.length).toBeGreaterThan(100);
		expect(files.some((file) => file.where === THE_ONE)).toBe(true);
	});

	it('is written in one file', () => {
		// The class, wherever it is written into markup. A second one is a second look and, sooner
		// or later, a second answer to whether it is announced.
		const writing = files
			.filter((file) => file.where !== THE_ONE)
			.filter((file) => /class="[^"]*\bproblem\b/.test(file.source))
			.map((file) => file.where);

		expect(writing).toEqual([]);
	});

	it('is written in that file, so the rule above is not vacuous', () => {
		const one = files.find((file) => file.where === THE_ONE);
		expect(/class="problem"/.test(one?.source ?? '')).toBe(true);
		expect(/role="alert"/.test(one?.source ?? '')).toBe(true);
	});

	it('leaves no failure announced the quiet way', () => {
		/*
		 * The other half, and why this check is worth more than the class name. A screen can stop
		 * using the shared component and still look right, with its own paragraph in the same red;
		 * what it gets wrong is `role="status"`, which does not interrupt, so the fault reaches
		 * somebody looking and is withheld from somebody who is not. No failure-shaped state may be
		 * announced that way.
		 */
		const quiet = files
			.filter((file) => file.where !== THE_ONE)
			.flatMap((file) =>
				[...file.source.matchAll(/<[^>]*role="status"[^>]*>\s*\{([^}]*)\}/g)]
					.filter((match) => /\b(problem|error|failure|refusal)\b/i.test(match[1]))
					.map((match) => `${file.where}: ${match[1].trim()}`)
			);

		expect(quiet).toEqual([]);
	});
});
