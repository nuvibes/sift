import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import Toaster from './Toaster.svelte';
// The component's own text, for the one check that has to read the stylesheet: jsdom lays nothing out.
import toasterSource from './Toaster.svelte?raw';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { place, thing } from '$lib/components/common/toast-pieces';

const opened = vi.hoisted(() => vi.fn());
vi.mock('$lib/settings-ui/settings-view', () => ({ openSettings: opened }));

/* A download's mark moves and others stand still: which toasts carry the class. */

let host: HTMLElement;
let mounted: Record<string, unknown>;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(Toaster, { target: host }) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	for (const toast of [...toasts.items]) toasts.dismiss(toast.id);
	flushSync();
	void unmount(mounted);
	host?.remove();
});

function mark(): HTMLElement | null {
	return host.querySelector('.mark');
}

describe('the mark that moves', () => {
	it('moves on the toast that stands while a fetch is running', () => {
		toasts.show('Downloading\u2026', { icon: 'download' });
		flushSync();

		expect(mark()?.classList.contains('fetching')).toBe(true);
	});

	it('does not move on the toast that says the fetch is over', () => {
		// Nearly the same words, opposite meaning.
		toasts.show('Downloaded. The file is in your downloads folder, ready to drag anywhere.');
		flushSync();

		expect(mark()?.classList.contains('fetching')).toBe(false);
	});

	it('does not move on an ordinary toast of any tone', () => {
		toasts.show('Could not stop that job.', { tone: 'error' });
		flushSync();

		expect(mark()?.classList.contains('fetching')).toBe(false);
	});
});

/* A named thing is a real link inside the sentence, and the whole sentence is what is heard. */
describe('a toast that names something', () => {
	it('draws the thing as a link to its page, where it sits in the sentence', () => {
		toasts.show(['3 files went into ', thing('collection', 'c1', 'Best of'), ' just now']);
		flushSync();

		const link = host.querySelector('a.named') as HTMLAnchorElement | null;
		expect(link?.getAttribute('href')).toBe('/collections/c1');
		expect(link?.textContent?.trim()).toBe('Best of');
		expect(host.querySelector('.message')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'3 files went into Best of just now'
		);
	});

	it('draws a place as a link to its address', () => {
		toasts.show(['Follow it in ', place('Activity', '/settings/jobs')]);
		flushSync();

		expect(host.querySelector('a.named')?.getAttribute('href')).toBe('/settings/jobs');
	});

	it('gives the dismiss button the whole sentence, name and all', () => {
		toasts.show(['The file was tagged ', thing('tag', 't1', 'Beach')]);
		flushSync();

		expect(host.querySelector('.close')?.getAttribute('aria-label')).toBe(
			'Dismiss: The file was tagged Beach'
		);
	});

	it('stops the work from the x of a toast reporting some, and only hides it from Dismiss', () => {
		let stopped = 0;
		const id = toasts.show('Deleting 0 of 30 files', {
			progress: { value: 0, max: 30 },
			action: { label: 'Dismiss', run: () => {} },
			close: { label: 'Cancel', run: () => (stopped += 1) }
		});
		flushSync();

		const close = host.querySelector<HTMLButtonElement>('.close')!;
		expect(close.getAttribute('aria-label')).toBe('Cancel: Deleting 0 of 30 files');
		close.click();
		flushSync();
		expect(stopped).toBe(1);
		expect(toasts.has(id)).toBe(true);

		host.querySelector<HTMLButtonElement>('.action')!.click();
		flushSync();
		expect(stopped).toBe(1);
		expect(toasts.has(id)).toBe(false);
	});

	it('draws no link at all for an ordinary message', () => {
		toasts.show('Link copied.');
		flushSync();

		expect(host.querySelector('a.named')).toBeNull();
	});
});

/* A long word stays inside the toast, asserted on the stylesheet since jsdom has no layout. */
describe('a long name', () => {
	const NAME = `Instagram${'810000000_1000000000001'.repeat(4)}.mp4`.slice(0, 90);

	/** One rule's body, comments removed so prose cannot stand in for the rule. */
	function ruleOf(selector: string): string {
		const styles = toasterSource.slice(toasterSource.lastIndexOf('<style>'));
		const start = styles.indexOf(`\t${selector} {`);
		const body = styles.slice(start, styles.indexOf('\n\t}', start));
		return body.replace(/\/\*[\s\S]*?\*\//g, '');
	}

	it('is said whole, not cut', () => {
		expect(NAME).toHaveLength(90);
		toasts.show(`Downloaded ${NAME}`, { tone: 'success' });
		flushSync();

		expect(host.querySelector('.message')?.textContent).toContain(NAME);
	});

	it('breaks inside the toast rather than running past its edge', () => {
		const message = ruleOf('.message');
		// The floor that lets the message be narrower than its longest word, and the break itself.
		expect(message).toContain('min-inline-size: 0;');
		expect(message).toContain('overflow-wrap: anywhere;');
	});
});

it('follows downloads and the benchmark for an admin only while the session is not locked', () => {
	expect(toasterSource).toMatch(/finishedDownloads\.follow\(session\.adminUnlocked\)/);
	expect(toasterSource).toMatch(/benchmarkRun\.follow\(session\.adminUnlocked\)/);
});

describe('the foot of the window', () => {
	it('stands above the Audio player and the selection bar, wide and at a phone width', () => {
		const styles = toasterSource
			.slice(toasterSource.lastIndexOf('<style>'))
			.replace(/\/\*[\s\S]*?\*\//g, '');
		const bottoms = [...styles.matchAll(/\bbottom: ([^;]+);/g)].map((match) => match[1]);
		expect(bottoms).toEqual([
			'calc(var(--space-4) + var(--over))',
			'calc(56px + var(--space-3) + var(--over))',
			// While a sheet from the foot is up.
			'auto'
		]);
	});

	it('leaves it on a phone for the top, over the sheet, while a sheet is up', () => {
		const phone = toasterSource.slice(toasterSource.lastIndexOf('@media'));
		const [, rule] = /\.menu-sheet[^{]*\.toaster \{([^}]*)\}/.exec(phone) ?? [];
		expect(rule).toMatch(/top: calc\(var\(--window-chrome\)/);
		expect(rule).toMatch(/z-index: calc\(var\(--z-menu\) \+ 1\)/);
	});
});

describe('a toast of a fault in Sift itself', () => {
	const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
	const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;
	const press = () => host.querySelector<HTMLButtonElement>('.action');
	/* Locked, so the toaster's own followers of an admin's downloads ask nothing here. */
	const signedInAs = (role: Viewer['role']) => {
		session.viewer = { id: 'u1', role, locked: true } as Viewer;
	};

	afterEach(() => {
		session.viewer = undefined;
		opened.mockClear();
	});

	it('opens the log at its line for an admin', () => {
		signedInAs('admin');
		toasts.show(SAID, { tone: 'error' });
		flushSync();

		expect(press()?.textContent?.trim()).toBe('Open the log');
		press()?.click();
		flushSync();
		expect(opened).toHaveBeenCalledWith('logs', 'activity.log.lines', undefined, REFERENCE);
		expect(toasts.items).toEqual([]);
	});

	it('stands its press under the words, so the reference has the width of the toast', () => {
		signedInAs('admin');
		toasts.show(SAID, { tone: 'error' });
		toasts.show('Removed', { action: { label: 'Undo', run: () => {} } });
		flushSync();

		const [fault, plain] = host.querySelectorAll('.toast');
		expect(fault.querySelector('.message > .action')?.textContent?.trim()).toBe('Open the log');
		expect(fault.querySelectorAll('.action')).toHaveLength(1);
		expect(plain.querySelector('.message > .action')).toBeNull();
		expect(plain.querySelector('.action')?.textContent?.trim()).toBe('Undo');
	});

	it('gives a guest the reference and no press', () => {
		signedInAs('guest');
		toasts.show(SAID, { tone: 'error' });
		flushSync();

		expect(host.querySelector('.message')?.textContent).toContain(REFERENCE);
		expect(press()).toBeNull();
	});

	it("keeps a toast's own press", () => {
		signedInAs('admin');
		toasts.show(SAID, { tone: 'error', action: { label: 'Unlock', run: () => {} } });
		flushSync();

		expect(press()?.textContent?.trim()).toBe('Unlock');
	});
});
