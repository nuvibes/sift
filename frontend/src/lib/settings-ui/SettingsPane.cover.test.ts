/* Which pane each Settings address draws, under which title, and what an address this account may
 * not open says instead. Every pane has its own test file, so each is a name here. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import SettingsPane from './SettingsPane.svelte';
import { SETTINGS_SECTIONS } from './sections';

const { session, pane } = vi.hoisted(() => ({
	session: { isAdmin: true },
	/* A component that draws only the name of the pane it stands for. */
	pane: (name: string) => (anchor: Comment) => {
		const drawn = document.createElement('p');
		drawn.className = 'the-pane';
		drawn.textContent = name;
		anchor.before(drawn);
	}
}));

vi.mock('$lib/shell/session.svelte', () => ({ session }));
vi.mock('$lib/library/LibraryScreen.svelte', () => ({ default: pane('LibraryScreen') }));
vi.mock('$lib/jobs/JobsScreen.svelte', () => ({ default: pane('JobsScreen') }));
vi.mock('./Sites.svelte', () => ({ default: pane('Sites') }));
vi.mock('./DownloadsSection.svelte', () => ({ default: pane('DownloadsSection') }));
vi.mock('./Swaps.svelte', () => ({ default: pane('Swaps') }));
vi.mock('./Editing.svelte', () => ({ default: pane('Editing') }));
vi.mock('./Playback.svelte', () => ({ default: pane('Playback') }));
vi.mock('./Profile.svelte', () => ({ default: pane('Profile') }));
vi.mock('./Appearance.svelte', () => ({ default: pane('Appearance') }));
vi.mock('./GetToKnow.svelte', () => ({ default: pane('GetToKnow') }));
vi.mock('./Insights.svelte', () => ({ default: pane('Insights') }));
vi.mock('./Privacy.svelte', () => ({ default: pane('Privacy') }));
vi.mock('./Users.svelte', () => ({ default: pane('Users') }));
vi.mock('./Shortcuts.svelte', () => ({ default: pane('Shortcuts') }));
vi.mock('./Faces.svelte', () => ({ default: pane('Faces') }));
vi.mock('./Semantic.svelte', () => ({ default: pane('Semantic') }));
vi.mock('./StashBoxesPane.svelte', () => ({ default: pane('StashBoxesPane') }));
vi.mock('./Music.svelte', () => ({ default: pane('Music') }));
vi.mock('./Watermarks.svelte', () => ({ default: pane('Watermarks') }));
vi.mock('./General.svelte', () => ({ default: pane('General') }));
vi.mock('./Performance.svelte', () => ({ default: pane('Performance') }));
vi.mock('./Maintenance.svelte', () => ({ default: pane('Maintenance') }));
vi.mock('./Backup.svelte', () => ({ default: pane('Backup') }));
vi.mock('./Updates.svelte', () => ({ default: pane('Updates') }));
vi.mock('./Documentation.svelte', () => ({ default: pane('Documentation') }));

/** Every section's address, and the pane it draws. */
const PANES: Record<string, string> = {
	library: 'LibraryScreen',
	tasks: 'JobsScreen',
	sites: 'Sites',
	downloads: 'DownloadsSection',
	swaps: 'Swaps',
	editing: 'Editing',
	playback: 'Playback',
	profile: 'Profile',
	appearance: 'Appearance',
	'get-to-know': 'GetToKnow',
	insights: 'Insights',
	privacy: 'Privacy',
	users: 'Users',
	shortcuts: 'Shortcuts',
	faces: 'Faces',
	semantic: 'Semantic',
	'stash-boxes': 'StashBoxesPane',
	music: 'Music',
	watermarks: 'Watermarks',
	general: 'General',
	performance: 'Performance',
	maintenance: 'Maintenance',
	backup: 'Backup',
	updates: 'Updates',
	documentation: 'Documentation'
};

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function open(section: string) {
	drawn = mount(SettingsPane, { target: host, props: { section } });
	flushSync();
}

const panes = () => [...host.querySelectorAll('.the-pane')].map((one) => one.textContent);

beforeEach(() => {
	session.isAdmin = true;
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

it.each(SETTINGS_SECTIONS.map((one) => [one.id, one.label]))(
	'draws the one pane of %s, titled %s',
	(id, label) => {
		open(id);

		expect(panes()).toEqual([PANES[id]]);
		expect(host.querySelector('h1, h2')?.textContent).toContain(label);
	}
);

it.each([
	['connections', 'Sites'],
	['accounts', 'Users'],
	['theater', 'Playback'],
	['logs', 'JobsScreen'],
	['about', 'Updates']
])('draws what took over from the older address %s', (address, name) => {
	open(address);

	expect(panes()).toEqual([name]);
});

it.each(SETTINGS_SECTIONS.map((one) => [one.id, one.admin === true] as const))(
	'opens %s to a guest unless it is for admins only',
	(id, adminOnly) => {
		session.isAdmin = false;

		open(id);

		expect(panes()).toEqual(adminOnly ? [] : [PANES[id]]);
		expect(host.textContent?.includes('Only admins can open this page.')).toBe(adminOnly);
	}
);

it('says a section that has no pane has no settings yet', () => {
	SETTINGS_SECTIONS.push({ id: 'lighthouse', label: 'Lighthouse', icon: 'folder' });
	try {
		open('lighthouse');
	} finally {
		SETTINGS_SECTIONS.pop();
	}

	expect(panes()).toEqual([]);
	expect(host.textContent).toContain("This page doesn't have any settings yet.");
});
