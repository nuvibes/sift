import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { goto } from '$app/navigation';
import BackButton from './BackButton.svelte';
import { noteAddress } from '$lib/shell/navigation.svelte';

const gone = vi.mocked(goto);

function cameFrom_wasAt(href: string) {
	noteAddress(new URL(href));
	noteAddress(new URL(`${window.location.origin}/people/anna`));
}

let host: HTMLDivElement;
let component: Record<string, unknown> | null = null;
let back: ReturnType<typeof vi.fn>;
let go: ReturnType<typeof vi.fn>;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	back = vi.fn();
	go = vi.fn();
	vi.stubGlobal('history', { back, go });
	gone.mockClear();
	sessionStorage.clear();
});

afterEach(() => {
	if (component) unmount(component);
	component = null;
	host.remove();
	vi.unstubAllGlobals();
});

type Drawn = { to?: string; label: string; onback?: () => void };

function draw(props: Drawn) {
	component = mount(BackButton, { target: host, props });
	flushSync();
}

function press(over: Partial<MouseEventInit> = {}): MouseEvent {
	const link = host.querySelector('a');
	if (!link) throw new Error('no link was drawn');
	const event = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ...over });
	link.dispatchEvent(event);
	return event;
}

it('goes to the remembered address when back is the place it names', () => {
	cameFrom_wasAt(`${window.location.origin}/people?from=abc`);
	draw({ to: '/people', label: 'People' });

	const event = press();

	expect(gone).toHaveBeenCalledExactlyOnceWith('/people?from=abc');
	expect(back).not.toHaveBeenCalled();
	expect(event.defaultPrevented).toBe(true);
});

it('follows the link when back is somewhere else', () => {
	cameFrom_wasAt(`${window.location.origin}/browse`);
	draw({ to: '/people', label: 'People' });

	press();

	expect(gone).not.toHaveBeenCalled();
});

it('follows the link for somebody who arrived here directly', () => {
	draw({ to: '/people', label: 'People' });

	press();

	expect(gone).not.toHaveBeenCalled();
});

it('leaves a modified click alone, whatever back would have been', () => {
	cameFrom_wasAt(`${window.location.origin}/people`);
	draw({ to: '/people', label: 'People' });

	for (const modifier of ['ctrlKey', 'metaKey', 'shiftKey', 'altKey'] as const) {
		press({ [modifier]: true });
	}
	press({ button: 1 });

	expect(gone).not.toHaveBeenCalled();
});

it('is still a plain button, going back, when it names nowhere', () => {
	draw({ label: 'All faces' });

	host.querySelector('button')?.click();

	expect(back).toHaveBeenCalledOnce();
	expect(host.querySelector('a')).toBeNull();
});

it('closes rather than moves when the caller handed it a way to close', () => {
	const onback = vi.fn();
	draw({ to: '/people', label: 'People', onback });

	host.querySelector('button')?.click();

	expect(onback).toHaveBeenCalledOnce();
	expect(back).not.toHaveBeenCalled();
});

it('steps back to the place it names where the browser can say it is the screen before', () => {
	const entries = ['/people?from=abc', '/people/anna', '/people/anna?tab=faces'].map(
		(path, index) => ({
			url: `${window.location.origin}${path}`,
			index
		})
	);
	vi.stubGlobal('navigation', { currentEntry: entries[2], entries: () => entries });
	draw({ to: '/people', label: 'People' });

	const event = press();

	expect(go).toHaveBeenCalledExactlyOnceWith(-2);
	expect(gone).not.toHaveBeenCalled();
	expect(back).not.toHaveBeenCalled();
	expect(event.defaultPrevented).toBe(true);
});
