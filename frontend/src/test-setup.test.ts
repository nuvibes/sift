import { mount } from 'svelte';
import { describe, expect, it, vi } from 'vitest';

import Listening from './listening.test.svelte';
import {
	NETWORK_REFUSED,
	isLibraryTeardownDerivedRead,
	noServerAt,
	refuseStrays,
	refuseTheNetwork,
	requestWords,
	stopTimers
} from './test-setup';

const DERIVED_INERT =
	'%c[svelte] derived_inert\n%cReading a derived belonging to a now-destroyed effect may result in stale values';

const LIBRARY_TIMER = [
	'Error',
	'    at Module.derived_inert (/work/sift/frontend/node_modules/svelte/src/internal/client/warnings.js:82:16)',
	'    at Object.get current [as current] (/work/sift/frontend/node_modules/svelte-toolbelt/dist/box/box-extras.svelte.js:11:23)',
	'    at Timeout._onTimeout (/work/sift/frontend/node_modules/bits-ui/dist/bits/utilities/dismissible-layer/use-dismissable-layer.svelte.js:46:36)',
	'    at listOnTimeout (node:internal/timers:605:17)'
].join('\n');

const OUR_COMPONENT = [
	'Error',
	'    at Module.derived_inert (/work/sift/frontend/node_modules/svelte/src/internal/client/warnings.js:82:16)',
	'    at Object.get current [as current] (/work/sift/frontend/node_modules/svelte-toolbelt/dist/box/box-extras.svelte.js:11:23)',
	'    at closed (/work/sift/frontend/src/lib/components/organize/DuplicatesPanel.svelte:71:9)'
].join('\n');

describe('the library teardown filter', () => {
	it('drops the warning a library timer raises after we have unmounted the component', () => {
		expect(isLibraryTeardownDerivedRead(DERIVED_INERT, LIBRARY_TIMER)).toBe(true);
	});

	it('keeps the same warning when our own code is the one reading it', () => {
		expect(isLibraryTeardownDerivedRead(DERIVED_INERT, OUR_COMPONENT)).toBe(false);
	});

	it('keeps every other warning the library raises', () => {
		const other = '%c[svelte] state_referenced_locally\n%cThis reference only captures...';
		expect(isLibraryTeardownDerivedRead(other, LIBRARY_TIMER)).toBe(false);
	});

	it('is not defeated by its own frame, which is in every stack it reads', () => {
		const withOurOwnFrame = [
			'Error',
			'    at console.warn (/work/sift/frontend/src/test-setup.ts:171:38)',
			...LIBRARY_TIMER.split('\n').slice(1)
		].join('\n');
		expect(isLibraryTeardownDerivedRead(DERIVED_INERT, withOurOwnFrame)).toBe(true);
	});

	it('keeps a warning that is not a string, rather than guessing at it', () => {
		expect(isLibraryTeardownDerivedRead({ message: 'derived_inert' }, LIBRARY_TIMER)).toBe(false);
	});
});

describe('the network guard', () => {
	it('is the fetch every test starts with', () => {
		expect(globalThis.fetch).toBe(refuseTheNetwork);
	});

	it('refuses a request, naming it, and the test that made it is told afterwards', async () => {
		await expect(fetch('http://localhost/api/loops')).rejects.toThrow(
			`${NETWORK_REFUSED}: GET http://localhost/api/loops`
		);
		expect(() => refuseStrays()).toThrow(/GET http:\/\/localhost\/api\/loops/);
		expect(() => refuseStrays()).not.toThrow();
	});

	it('answers a path a file named as a server that is not there, and nothing else', async () => {
		noServerAt('/api/insights/path');
		await expect(fetch('http://localhost:3000/api/insights/path?x=1')).rejects.toThrow(
			'Nothing is listening in this test'
		);
		await expect(fetch('/api/insights/path')).rejects.toBeInstanceOf(TypeError);
		expect(() => refuseStrays()).not.toThrow();
		await expect(fetch('http://localhost:3000/api/insights')).rejects.toThrow(NETWORK_REFUSED);
		expect(() => refuseStrays()).toThrow(/GET http:\/\/localhost:3000\/api\/insights$/m);
	});

	it('says nothing when nothing went out', () => {
		expect(() => refuseStrays()).not.toThrow();
	});

	it('names the method and the address, whichever shape the request came in', () => {
		expect(requestWords('/health')).toBe('GET /health');
		expect(requestWords(new URL('http://localhost/api/tags'), { method: 'put' })).toBe(
			'PUT http://localhost/api/tags'
		);
		expect(requestWords(new Request('http://localhost/api/sites', { method: 'POST' }))).toBe(
			'POST http://localhost/api/sites'
		);
	});
});

describe('the timers a file leaves running', () => {
	it('are stopped, so none lands after the page is gone', async () => {
		const landed = vi.fn();
		setInterval(landed, 1);
		window.setTimeout(landed, 1);

		stopTimers();
		await new Promise((done) => setTimeout(done, 30));

		expect(landed).not.toHaveBeenCalled();
	});
});

describe('a poll a test leaves running', () => {
	const asked = vi.fn();

	it('asks in its own test', async () => {
		setInterval(asked, 1);
		document.body.style.overflow = 'hidden';
		await vi.waitFor(() => expect(asked).toHaveBeenCalled());
	});

	it('leaves a frame it asked for undrawn', () => {
		requestAnimationFrame(asked);
	});

	it('does not ask in the next, and the page scrolls and draws again', async () => {
		asked.mockClear();
		await new Promise((done) => setTimeout(done, 30));
		expect(asked).not.toHaveBeenCalled();
		expect(document.body.style.overflow).toBe('');
		const drew = vi.fn();
		requestAnimationFrame(drew);
		await vi.waitFor(() => expect(drew).toHaveBeenCalled());
	});
});

describe('what jsdom leaves out and a browser answers', () => {
	it('says a part is not inert, and writes the attribute when it is', () => {
		const part = document.createElement('div');
		expect(part.inert).toBe(false);
		part.inert = true;
		expect(part.hasAttribute('inert')).toBe(true);
		part.removeAttribute('inert');
		expect(part.inert).toBe(false);
	});

	it('says nothing fills the screen', () => {
		expect(document.fullscreenElement).toBeNull();
	});
});

describe('a component a test left on the page', () => {
	const heard = vi.fn();

	it('is drawn and listens in its own test', () => {
		mount(Listening, { target: document.body, props: { heard } });
		window.dispatchEvent(new Event('resize'));
		expect(heard).toHaveBeenCalledTimes(1);
		expect(document.body.textContent).toContain('listening');
	});

	it('is gone in the next', () => {
		window.dispatchEvent(new Event('resize'));
		expect(heard).toHaveBeenCalledTimes(1);
		expect(document.body.textContent).not.toContain('listening');
	});
});
