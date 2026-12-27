// SPDX-License-Identifier: AGPL-3.0-or-later
/* The mark in the top bar: Stop ends on the verdict from any page, and says when it did not work. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const went = vi.hoisted(() => ({
	open: vi.fn(),
	show: vi.fn(),
	said: vi.fn(),
	state: {} as { settings?: string }
}));
vi.mock('$app/state', () => ({ page: { state: went.state } }));
vi.mock('$lib/settings-ui/settings-view', () => ({
	openSettings: went.open,
	showSettingsSection: went.show
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: went.said } }));

import { COPY, SEARCHABLE, VERDICT_KEY as key } from '$lib/settings-ui/Recorder.search';
import RecordingMark from './RecordingMark.svelte';
import { recorder, type Recording } from './recording.svelte';

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | null = null;
const [{ section, show }] = SEARCHABLE;

function press(after: () => void): Promise<void> {
	vi.spyOn(recorder, 'resume').mockResolvedValue(undefined);
	const stopped = vi.spyOn(recorder, 'stop').mockImplementation(async () => after());
	recorder.state = { running: { id: 'rec1' }, kept: [] } as never;
	drawn = mount(RecordingMark, { target: host });
	flushSync();
	host.querySelector<HTMLButtonElement>(`button[aria-label="${COPY.markLabel}"]`)!.click();
	return stopped.mock.results[0].value as Promise<void>;
}

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
	recorder.failed = false;
	recorder.shown = null;
	delete went.state.settings;
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host.remove();
	recorder.state = null;
	recorder.shown = null;
	recorder.failed = false;
	vi.restoreAllMocks();
	vi.clearAllMocks();
});

it('opens the verdict over the page the press was made on', async () => {
	await press(() => void (recorder.shown = { id: 'rec1' } as Recording));
	await Promise.resolve();
	expect(went.open).toHaveBeenCalledWith(section, key, show);
	expect(went.show).not.toHaveBeenCalled();
	expect(went.said).not.toHaveBeenCalled();
});

it('moves an open settings panel to the verdict instead of opening a second', async () => {
	went.state.settings = 'general';
	await press(() => void (recorder.shown = { id: 'rec1' } as Recording));
	await Promise.resolve();
	expect(went.show).toHaveBeenCalledWith(section, key, show);
	expect(went.open).not.toHaveBeenCalled();
});

it('says a Stop that did not work, and opens nothing', async () => {
	await press(() => void (recorder.failed = true));
	await Promise.resolve();
	expect(went.said).toHaveBeenCalledWith(COPY.cannotStart, {
		tone: 'error',
		failure: null
	});
	expect(went.open).not.toHaveBeenCalled();
});

it('is not drawn while nothing is recording', () => {
	vi.spyOn(recorder, 'resume').mockResolvedValue(undefined);
	drawn = mount(RecordingMark, { target: host });
	flushSync();
	expect(host.textContent?.trim()).toBe('');
});
