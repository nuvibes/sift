// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A Yes on a person's own page says which faces are theirs now, with an Undo that puts them back
 * under Needs your input. A long one is a task: the press says what it handed over ("Confirming N
 * faces") and offers no Undo yet. Either marks her while the re-match runs. The server is faked.
 */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const at = vi.hoisted(() => ({ url: new URL('http://localhost/organize/known-people/person-1') }));
const said = vi.hoisted(() => [] as unknown[]);
const posted = vi.hoisted(() => [] as string[]);
const server = vi.hoisted(() => ({ running: false, reads: 0 }));
let offered: { label: string; run: () => void } | undefined;

vi.mock('$app/state', () => ({
	page: {
		get url() {
			return at.url;
		},
		params: { id: 'person-1' },
		state: {}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: () => {}, pushState: () => {} }));
vi.mock('$lib/library/changes.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/library/changes.svelte')>(
		'$lib/library/changes.svelte'
	)),
	reloadOnLibraryChange: () => {}
}));
vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: {
		show: (words: unknown, options?: { action?: typeof offered }) => {
			said.push(words);
			offered = options?.action;
		}
	}
}));

function face(id: string, attribution: string) {
	return {
		track_id: id,
		asset_id: `asset-${id}`,
		started_ms: 0,
		ended_ms: 0,
		art: 'a',
		person_id: 'person-1',
		person_name: 'Wren Halloway',
		confidence: null,
		attribution,
		is_reference: false
	};
}

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string) => {
			if (!path.startsWith('/faces/identified/people/')) return { jobs: [] };
			server.reads += 1;
			return {
				items: ['f1', 'f2', 'f3'].map((id) => face(id, 'suggested')),
				total: 3,
				offset: 0,
				person_name: 'Wren Halloway',
				waiting: 3,
				confirmed: 0,
				matched: 3
			};
		}),
		post: vi.fn(async (path: string) => {
			posted.push(path);
			if (path.endsWith('/undo')) return { undone: true, put_back: 3, of: 3 };
			return {
				changed: 3,
				person_id: 'person-1',
				offered: 0,
				skipped: 0,
				running: server.running,
				decision_id: server.running ? null : 'yes-1'
			};
		}),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	}
}));

import IdentifiedForPerson from './IdentifiedForPerson.svelte';
import { rematching } from '$lib/components/faces/WaitingForYou.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function pressYes() {
	at.url = new URL('http://localhost/organize/known-people/person-1?show=suggested');
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(IdentifiedForPerson, { target: host }) as Record<string, unknown>;
	await vi.waitFor(async () => {
		await settle();
		const yes = [...document.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
			(one.textContent ?? '').includes('Yes (')
		);
		expect(yes?.disabled).toBe(false);
	});
	[...document.querySelectorAll<HTMLButtonElement>('button')]
		.find((one) => (one.textContent ?? '').includes('Yes ('))
		?.click();
	await settle();
}

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
	rematching.people.clear();
	said.length = 0;
	posted.length = 0;
	offered = undefined;
	server.running = false;
	server.reads = 0;
});

it('says which faces a Yes confirmed, and its Undo asks for them again', async () => {
	await pressYes();

	expect(said).toEqual([
		['3 faces are ', { text: 'Wren Halloway', kind: 'person', id: 'person-1' }, '']
	]);
	expect(rematching.people.has('person-1')).toBe(true);
	expect(offered?.label).toBe('Undo');
	const reads = server.reads;

	offered?.run();
	await settle();

	expect(posted).toEqual([
		'/faces/look-alikes/person-1/confirm',
		'/workbench/decisions/yes-1/undo'
	]);
	expect(server.reads).toBe(reads + 1);
});

it('says what a long Yes handed over, with no Undo yet, and marks her', async () => {
	server.running = true;
	await pressYes();

	expect(posted).toEqual(['/faces/look-alikes/person-1/confirm']);
	expect(said).toEqual(['Confirming 3 faces']);
	expect(offered).toBeUndefined();
	expect(rematching.people.has('person-1')).toBe(true);
});
