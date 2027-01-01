import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import duplicatesPanelSource from './DuplicatesPanel.svelte?raw';
import { flushSync, mount, tick, unmount } from 'svelte';
import { BLANK_PICTURE } from '$lib/people/faces.svelte';
import type { Group, GroupFile, Marked, Outcome } from '$lib/settings-ui/maintenance-state.svelte';

const shared = vi.hoisted(() => {
	const nothing: Outcome = {
		settled: 0,
		removed: 0,
		copies: 0,
		refused: 0,
		refusedFiles: [],
		keptMissing: [],
		unknown: 0,
		decision: null
	};
	const confirmMarked = vi.fn(async (_marked: Marked[]) => nothing);
	const dismissGroup = vi.fn(async (_group: Group) => nothing);
	const fillGroups = vi.fn(async (_paging: unknown, _needsYou: boolean) => false);
	const loadCarry = vi.fn(async () => {});
	const carryEverywhere = vi.fn(async () => ({ files: 0 }));
	const scanNow = vi.fn(async () => undefined);
	const openAsset = vi.fn((_id: string, _among: unknown[]) => {});

	class FakeMaintenance {
		groups: Group[] = [];
		chosen: Record<string, string> = {};
		summary = {
			total: 0,
			offset: 0,
			needsYou: 0,
			matching: 0,
			pendingTotal: 0,
			concealed: 0,
			awaitingFingerprint: 0,
			awaitingOne: null as { id: string; name: string } | null,
			cannotFingerprint: 0,
			level: 'medium',
			maxDurationGapMs: null as number | null,
			rule: 'higher_res' as const,
			rules: [
				{ key: 'higher_res', label: 'Higher resolution' },
				{ key: 'larger', label: 'Larger file' }
			],
			levels: [
				{ key: 'exact', label: 'Exact - identical' },
				{ key: 'medium', label: 'Medium - re-encoded' }
			],
			maxDurationGapLimit: 3600,
			maxDurationGapWord: 'No limit' as string | null
		};
		uncompared: { id: string; name: string } | null = null;
		loaded = true;
		loading = false;
		problem: string | null = null;
		busy = false;
		carry = { groups: 0, files: 0 };

		constructor() {
			shared.arrange(this);
			shared.built.push(this);
		}
		keeperOf(group: Group): string | null {
			const key = group.files[0]?.id ?? '';
			const mine = this.chosen[key];
			if (mine && group.files.some((one) => one.id === mine)) return mine;
			return group.keeper ?? null;
		}
		choose(group: Group, fileId: string): void {
			this.chosen = { ...this.chosen, [group.files[0]?.id ?? '']: fileId };
		}
		markedIn(group: Group): Marked {
			return { group, keep: this.keeperOf(group) };
		}
		get marked(): Marked[] {
			return this.groups
				.filter((one) => !one.too_big)
				.map((one) => this.markedIn(one))
				.filter((one) => one.keep !== null);
		}
		goingFrom(marked: Marked[]): GroupFile[] {
			return marked.flatMap(({ group, keep }) => group.files.filter((one) => one.id !== keep));
		}
		fillGroups = fillGroups;
		loadCarry = loadCarry;
		carryEverywhere = carryEverywhere;
		confirmMarked = confirmMarked;
		dismissGroup = dismissGroup;
		missingFrom = async (): Promise<string[] | null> => [];
		scanNow = scanNow;
	}

	return {
		carryEverywhere,
		confirmMarked,
		dismissGroup,
		loadCarry,
		fillGroups,
		openAsset,
		scanNow,
		FakeMaintenance,
		built: [] as FakeMaintenance[],
		arrange: (_one: FakeMaintenance) => {}
	};
});

const { confirmMarked, dismissGroup, openAsset, scanNow } = shared;
type FakeMaintenance = InstanceType<typeof shared.FakeMaintenance>;

vi.mock('$lib/settings-ui/maintenance-state.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/settings-ui/maintenance-state.svelte')>();
	return { ...real, Maintenance: shared.FakeMaintenance };
});

vi.mock('$lib/organize/organize.svelte', () => ({ answered: { changed: vi.fn() } }));
const compared = vi.hoisted(() => ({
	last: null as null | { ended_at: number; outcome: string; said: string | null }
}));
vi.mock('$lib/jobs/tasks.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/jobs/tasks.svelte')>()),
	taskList: {
		ensure: vi.fn(async () => {}),
		row: (id: string) =>
			id === 'duplicates' && compared.last ? { id, last: compared.last } : undefined
	}
}));
vi.mock('$lib/player/asset-view', () => ({ openAsset: shared.openAsset }));
vi.mock('$lib/settings-ui/settings-view', () => ({
	openSettings: vi.fn(),
	openSettingsInstead: () => () => {}
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	saveSettings: vi.fn()
}));

import DuplicatesPanel from './DuplicatesPanel.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
let store: FakeMaintenance;

function file(id: string, over: Partial<GroupFile> = {}): GroupFile {
	return {
		id,
		media_type: 'video',
		concealed: false,
		original_filename: `${id}.mp4`,
		copies: 1,
		where: `Videos/${id}.mp4`,
		size_bytes: 1000,
		width: 1920,
		height: 1080,
		duration_ms: 1000,
		container: 'mp4',
		added_at: 100,
		art: null,
		...over
	};
}

function group(over: Partial<Group> = {}): Group {
	return {
		files: [file('asset-a'), file('asset-b')],
		method: 'phash',
		distance: 1,
		keeper: 'asset-a',
		too_big: false,
		...over
	};
}

function draw(arrange: (one: FakeMaintenance) => void): HTMLElement {
	shared.arrange = arrange as (one: unknown) => void;
	shared.built.length = 0;
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(DuplicatesPanel, { target: host }) as Record<string, unknown>;
	flushSync();
	store = shared.built[0];
	return host;
}

function undraw(): void {
	for (const one of document.body.querySelectorAll('button')) {
		if (one.textContent?.trim() === 'Cancel') one.click();
	}
	flushSync();
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
}

function press(shown: HTMLElement, words: string): void {
	const button = [...shown.querySelectorAll('button')].find((one) =>
		one.textContent?.includes(words)
	);
	button?.click();
	flushSync();
}

beforeEach(() => {
	confirmMarked.mockClear();
	dismissGroup.mockClear();
	openAsset.mockClear();
	scanNow.mockClear();
});

afterEach(() => {
	undraw();
	shared.arrange = () => {};
});

describe('what an empty list means', () => {
	it('says how many videos have not been fingerprinted, so the queue is not read as clean', () => {
		const shown = draw((one) => {
			one.summary.awaitingFingerprint = 4;
		});

		expect(shown.textContent).toContain('4');
		expect(shown.textContent).toContain("don't have fingerprints yet");
	});

	it('writes a count under the bar the way every screen writes a number', () => {
		const shown = draw((one) => {
			one.summary.awaitingFingerprint = 2036;
			one.summary.cannotFingerprint = 1250;
		});

		expect(shown.textContent).toContain('2,036');
		expect(shown.textContent).toContain('1,250');
		expect(shown.textContent).not.toContain('2036');
	});

	it('reads one waiting video as singular rather than as "1 videos have"', () => {
		const shown = draw((one) => {
			one.summary.awaitingFingerprint = 1;
		});

		expect(shown.textContent).toContain("video doesn't have a fingerprint yet");
		expect(shown.textContent).not.toContain("videos don't");
	});

	it('names the one waiting video, as the way to it', () => {
		const shown = draw((one) => {
			one.summary.awaitingFingerprint = 1;
			one.summary.awaitingOne = { id: 'f7', name: 'dunes.mp4' };
		});

		expect(shown.textContent?.replace(/\s+/g, ' ')).toContain(
			"doesn't have a fingerprint yet, so it isn't"
		);
		const link = [...shown.querySelectorAll('a')].find((one) => one.textContent === 'dunes.mp4');
		expect(link?.getAttribute('href')).toContain('f7');
	});

	it('says how many files can never be compared at all', () => {
		const shown = draw((one) => {
			one.summary.cannotFingerprint = 5;
		});

		expect(shown.textContent).toContain('5');
		expect(shown.textContent).toContain("files can't");
		expect(shown.textContent).toContain('No duplicates to review.');
		const which = [...shown.querySelectorAll('a')].find((one) =>
			/^5\s+files$/.test(one.textContent?.trim() ?? '')
		);
		expect(which?.getAttribute('href')).toBe('/browse?left_out=fingerprints');
	});

	it('names the one file that can never be compared, as the way to it', () => {
		const shown = draw((one) => {
			one.summary.cannotFingerprint = 1;
			one.uncompared = { id: 'f1', name: 'dunes.mp4' };
		});

		expect(shown.textContent?.replace(/\s+/g, ' ')).toContain("be compared. Sift couldn't read");
		expect(shown.querySelector('a[href="/asset/f1"]')).not.toBeNull();
		expect(shown.textContent).not.toContain('Show which');
	});

	it('reads one such file as singular rather than as "1 files cannot"', () => {
		const shown = draw((one) => {
			one.summary.cannotFingerprint = 1;
		});

		expect(shown.textContent).toContain("file can't");
		expect(shown.textContent).not.toContain("files can't");
	});

	it('says nothing about uncomparable files when every file can be compared', () => {
		const shown = draw(() => {});

		expect(shown.textContent).not.toContain("can't be compared");
	});

	it('says how many pairs the closeness setting is holding back', () => {
		const shown = draw((one) => {
			one.summary.pendingTotal = 9;
			one.summary.matching = 2;
		});

		expect(shown.textContent).toContain('7');
		expect(shown.textContent).toContain('with a looser setting');
	});

	it('says nothing about hidden pairs when the setting hides none', () => {
		const shown = draw((one) => {
			one.summary.pendingTotal = 2;
			one.summary.matching = 5;
		});

		expect(shown.textContent).not.toContain('with a looser setting');
	});

	it('says how many groups are behind a vault this session has not opened', () => {
		const shown = draw((one) => {
			one.summary.concealed = 3;
		});

		expect(shown.textContent).toContain('groups are');
	});

	it('tells a clean library apart from a filtered one', () => {
		const clean = draw((one) => {
			one.summary.pendingTotal = 0;
		});
		expect(clean.textContent).toContain('No duplicates to review.');

		undraw();

		const filtered = draw((one) => {
			one.summary.pendingTotal = 6;
		});
		expect(filtered.textContent).toContain('No duplicates with your current settings');
	});

	it('does not say the library is clean when the read failed', () => {
		const shown = draw((one) => {
			one.loaded = false;
			one.loading = false;
		});

		expect(shown.textContent).toContain("Sift couldn't load duplicates");
		expect(shown.textContent).not.toContain('No duplicates to review');
	});
});

describe('the mark, which is the whole inversion', () => {
	it('carries all three dials, and each writes its own setting', async () => {
		const shown = draw((one) => {
			one.groups = [group()];
		});

		const labels = [...shown.querySelectorAll('.bar span')].map((one) => one.textContent?.trim());
		expect(labels).toContain('Keep');
		expect(labels).toContain('Alike');
		expect(labels).toContain('Length within');
	});

	it('says which file the rule would keep, in words and not only in colour', () => {
		const shown = draw((one) => {
			one.groups = [group()];
			one.summary.total = 1;
		});

		expect(shown.textContent).toContain('Keeping this one');
		expect(shown.textContent).toContain('Keep this one instead');
	});

	it('moves the mark when somebody overrides it, and writes nothing', () => {
		const shown = draw((one) => {
			one.groups = [group()];
		});

		press(shown, 'Keep this one instead');

		expect(store.keeperOf(store.groups[0])).toBe('asset-b');
		expect(confirmMarked).not.toHaveBeenCalled();
	});

	it('draws both of two groups that share their smallest file', () => {
		const shown = draw((one) => {
			one.groups = [
				group({ method: 'videohash', distance: 0 }),
				group({ method: 'video_phash', distance: 0 })
			];
		});

		expect(shown.querySelectorAll('.groups > li')).toHaveLength(2);
		expect(shown.querySelectorAll('.groups header .chip')).toHaveLength(2);
	});

	it('says what a group would cost: how many go, and what that frees', () => {
		const shown = draw((one) => {
			one.groups = [
				group({
					files: [file('a', { size_bytes: 4000 }), file('b', { size_bytes: 1500 })],
					keeper: 'a'
				})
			];
		});

		expect(shown.textContent).toContain('2 files, 1 would be deleted, frees 1.5 kB');
	});

	it('says plainly when no rule could choose, rather than leaving the group looking unfinished', () => {
		const shown = draw((one) => {
			one.groups = [group({ keeper: null })];
		});

		expect(shown.textContent).toContain("and Sift couldn't choose between them");
		expect(shown.textContent).not.toContain('Keeping this one');
	});

	it('offers nothing at all on a chain, and says the answer is a tighter dial', () => {
		const shown = draw((one) => {
			one.groups = [
				group({ files: [file('a'), file('b'), file('c')], keeper: null, too_big: true })
			];
		});

		expect(shown.textContent?.replace(/\s+/g, ' ')).toContain(
			'Each file in this chain is similar to the next one, but the first and last may look completely different'
		);
		expect(shown.textContent).toContain('choose a stricter setting');
		expect(shown.querySelector('a[href*="dedup.level"]')).toBeNull();
		expect(shown.querySelector('a[href^="/organize/duplicates/"]')).not.toBeNull();
		expect(shown.textContent).not.toContain('Keep this one instead');
		expect(shown.textContent).not.toContain('Keep all');
	});

	it('draws a locked file as locked and says nothing else about it', () => {
		const shown = draw((one) => {
			one.groups = [
				group({
					files: [file('a'), file('b', { concealed: true, original_filename: null, where: null })],
					keeper: null
				})
			];
		});

		expect(shown.textContent).toContain('Unlock Hidden to see this file');
		expect(shown.textContent).not.toContain('b.mp4');
	});

	it('draws a locked file as the hidden mark, and asks the server for no picture of it', () => {
		const shown = draw((one) => {
			one.groups = [
				group({
					files: [file('a'), file('b', { concealed: true, original_filename: null, where: null })],
					keeper: null
				})
			];
		});

		const sources = [...shown.querySelectorAll('img')].map((one) => one.getAttribute('src') ?? '');
		expect(sources.some((src) => src.includes('/api/assets/b/'))).toBe(false);
		expect(sources.filter((src) => src.startsWith('data:image/svg+xml,'))).toHaveLength(1);
		expect(sources.some((src) => src.includes('/api/assets/a/thumb'))).toBe(true);
	});

	it('opens the PLAYER on a thumbnail, with the group as what it can step through', () => {
		const shown = draw((one) => {
			one.groups = [group({ files: [file('a'), file('b', { media_type: 'image' })] })];
		});

		const preview = shown.querySelector<HTMLElement>('button[aria-label^="Open "]');
		preview?.click();
		flushSync();

		expect(openAsset).toHaveBeenCalledWith('a', [
			{ id: 'a', runs: true },
			{ id: 'b', runs: false }
		]);
	});

	it('draws the path of each file, because the pictures are the same picture', () => {
		const shown = draw((one) => {
			one.groups = [
				group({
					files: [
						file('a', { where: 'Videos/2024/clip.mp4' }),
						file('b', { where: 'Backup/clip.mp4' })
					]
				})
			];
		});

		expect(shown.textContent).toContain('Videos/2024/clip.mp4');
		expect(shown.textContent).toContain('Backup/clip.mp4');
	});
});

describe('the sentence in front of the page confirm', () => {
	it('names the groups, the files that go, and what that frees', () => {
		const shown = draw((one) => {
			one.groups = [
				group({
					files: [file('a', { size_bytes: 5000 }), file('b', { size_bytes: 2000 })],
					keeper: 'a'
				}),
				group({
					files: [file('c', { size_bytes: 5000 }), file('d', { size_bytes: 3000 })],
					keeper: 'c'
				}),
				group({ files: [file('e'), file('f')], keeper: null }),
				group({ files: [file('g'), file('h')], keeper: null, too_big: true })
			];
		});

		press(shown, 'Delete other copies on this page');

		const said = document.body.textContent ?? '';
		expect(said).toContain('groups');
		expect(said).toContain('the other 2 from your disk');
		expect(said).toContain('This frees up 5.0 kB');
		expect(said).toContain('permanently deletes');
	});

	it('counts only the groups it would act on, in the question the button asks', () => {
		const shown = draw((one) => {
			one.groups = [group(), group({ files: [file('c'), file('d')], keeper: null })];
		});

		expect(shown.textContent).not.toContain('Delete other copies on this page (');
		press(shown, 'Delete other copies on this page');
		expect(document.body.textContent).toContain('For 1 group');
	});

	it('deletes nothing merely by being asked about', () => {
		const shown = draw((one) => {
			one.groups = [group()];
		});

		press(shown, 'Delete other copies on this page');

		expect(confirmMarked).not.toHaveBeenCalled();
	});

	it('cannot be pressed when the rule chose in nothing on the page', () => {
		const shown = draw((one) => {
			one.groups = [group({ keeper: null })];
		});

		const button = [...shown.querySelectorAll('button')].find((one) =>
			one.textContent?.includes('Delete other copies on this page')
		);

		expect(button?.disabled).toBe(true);
	});
});

describe('the ones that need a person', () => {
	it('says nothing of copies chosen where there is no group', () => {
		const shown = draw((one) => {
			one.groups = [];
			one.summary.total = 0;
			one.summary.needsYou = 0;
		});

		expect(shown.querySelector('.standing')?.textContent ?? '').not.toContain('Sift chose');
		expect(shown.querySelector('.standing')?.textContent ?? '').not.toContain('0 groups');
	});

	it('offers to show only those, and says how many there are in the sentence', () => {
		const shown = draw((one) => {
			one.groups = [group()];
			one.summary.needsYou = 7;
		});

		expect(shown.textContent).toContain('Show groups that need your input');
		expect(shown.querySelector('.standing')?.textContent).toContain('7 need your input.');
	});

	it('draws its door in the same tone as the two buttons beside it', () => {
		const shown = draw((one) => {
			one.groups = [group()];
			one.summary.needsYou = 7;
		});

		const tones = [...shown.querySelectorAll<HTMLElement>('.presses .btn')].map((one) =>
			['primary', 'secondary', 'ghost'].find((tone) => one.classList.contains(tone))
		);
		expect(tones.length).toBeGreaterThan(1);
		expect(new Set(tones)).toEqual(new Set(['secondary']));
	});

	it('says nothing about them when a rule chose in every group', () => {
		const shown = draw((one) => {
			one.groups = [group()];
			one.summary.needsYou = 0;
		});

		expect(shown.textContent).not.toContain('need your input');
	});
});

describe('copying details to the duplicates', () => {
	it('says how many files would gain something before anything is pressed', () => {
		const shown = draw((one) => {
			one.groups = [group()];
			one.carry = { groups: 3, files: 4 };
		});

		expect(shown.querySelector('.standing')?.textContent).toContain(
			'4 files can copy details from a duplicate.'
		);
		expect(shown.textContent).toContain('Copy details');
	});

	it('says nothing at all when every duplicate already has the details of its copy', () => {
		const shown = draw((one) => {
			one.groups = [group()];
			one.carry = { groups: 0, files: 0 };
		});

		expect(shown.textContent).not.toContain('Copy details');
	});

	it('asks first, and says nothing is deleted and each file can be undone on its own', () => {
		const shown = draw((one) => {
			one.groups = [group()];
			one.carry = { groups: 1, files: 1 };
		});

		press(shown, 'Copy details');

		const said = document.body.textContent ?? '';
		expect(said).toContain('1 file in 1 group');
		expect(said).toContain('get the Person or Site from a copy that looks the same.');
		expect(said).toContain('deleted');
		expect(said).toContain('Copy details to the duplicates?');
		expect(shared.carryEverywhere).not.toHaveBeenCalled();
	});
});

describe('saying these are different', () => {
	it('asks before writing an answer that lasts for ever', async () => {
		const shown = draw((one) => {
			one.groups = [group({ files: [file('a'), file('b'), file('c')] })];
		});

		press(shown, 'Keep all');
		await tick();
		flushSync();

		const said = document.body.textContent ?? '';
		expect(said).toContain("Sift keeps all 3 files and won't");
		expect(said).toContain('Keep all 3 files?');
		expect(said).toContain('suggest them as duplicates again');
		expect(dismissGroup).not.toHaveBeenCalled();
	});

	it('offers no Keep all on a group holding a file in a locked vault', () => {
		const shown = draw((one) => {
			one.groups = [
				group({
					files: [file('a'), file('b', { concealed: true, original_filename: null, where: null })]
				})
			];
		});

		const words = [...shown.querySelectorAll('button')].map((b) => b.textContent?.trim());
		expect(words).not.toContain('Keep all');
	});
});

it('draws the shape of each dial until its setting is read, never the value it started with', () => {
	const waiting = draw((one) => {
		one.loaded = false;
		one.loading = true;
		one.summary = { ...one.summary, rules: [], levels: [] };
	});
	expect(waiting.querySelectorAll('.dial-unread')).toHaveLength(3);
	expect(waiting.querySelector('.dials')?.textContent).not.toMatch(/higher_res|medium|sec/);

	undraw();
	const read = draw((one) => {
		one.groups = [group()];
	});
	expect(read.querySelectorAll('.dial-unread')).toHaveLength(0);
	expect(read.querySelector('.dials')?.textContent).toContain('Higher resolution');
});

it('says when the files were last compared, from the task on record, under the bar', () => {
	compared.last = { ended_at: Math.floor(Date.now() / 1000) - 7200, outcome: 'done', said: null };
	try {
		const shown = draw((one) => {
			one.groups = [group()];
		});
		expect(shown.querySelector('.standing')?.textContent).toContain(
			'Last checked for duplicates 2 hours ago.'
		);
	} finally {
		compared.last = null;
	}
});

describe('a library that was already there when Sift was installed', () => {
	it('offers a scan, because nothing is arriving for one to settle after', () => {
		const shown = draw((one) => {
			one.groups = [];
		});

		press(shown, 'Scan for duplicates now');

		expect(scanNow).toHaveBeenCalled();
	});
});

it('asks for each still by the address that names it, so a second visit asks nothing', () => {
	const shown = draw((one) => {
		one.groups = [group({ files: [file('a', { art: 'tok1' }), file('b')] })];
	});

	expect([...shown.querySelectorAll('img')].map((one) => one.getAttribute('src'))).toEqual([
		'/api/assets/a/thumb?v=tok1',
		'/api/assets/b/thumb'
	]);
});

it('leaves the picture ground where a still cannot be drawn, not a broken picture', () => {
	const shown = draw((one) => {
		one.groups = [group({ files: [file('a'), file('b')] })];
	});

	const still = shown.querySelector<HTMLImageElement>('.file img')!;
	still.dispatchEvent(new Event('error'));

	expect(still.getAttribute('src')).toBe(BLANK_PICTURE);
});

describe('the tiles of one group', () => {
	it('puts every keep press at the foot of its tile', async () => {
		const shown = draw((one) => {
			one.groups = [group()];
		});
		const press = shown.querySelector('.file > .choose') as HTMLElement;
		expect(press.textContent).toContain('Keep this one instead');
		const kept = shown.querySelector('.kept') as HTMLElement;
		applyStyles(duplicatesPanelSource, press.closest('.file'));
		expect(getComputedStyle(press).marginBlockStart).toBe('auto');
		expect(getComputedStyle(kept).marginBlockStart).toBe('auto');
		expect(getComputedStyle(kept).getPropertyValue('min-block-size')).toBe('var(--control-height)');
		removeStyles();
		undraw();
	});

	it('lays every card of a group in one row, counting columns at the smallest card', async () => {
		const eight = Array.from({ length: 8 }, (_, n) => file(`asset-${n}`));
		const shown = draw((one) => {
			one.groups = [group({ files: eight, keeper: 'asset-0' })];
		});
		const files = shown.querySelector('.files') as HTMLElement;
		applyStyles(duplicatesPanelSource, files);
		expect(files.querySelectorAll('.file')).toHaveLength(8);
		expect(files.style.getPropertyValue('--cards')).toBe('8');
		const style = getComputedStyle(files);
		expect(style.gridTemplateColumns).toBe('repeat(auto-fit, minmax(min(120px, 100%), 1fr))');
		expect(style.getPropertyValue('--card')).toBe('160px');
		expect(style.getPropertyValue('max-inline-size')).toContain('var(--cards) * var(--card)');
		removeStyles();
		undraw();
	});

	it('gives a name places to wrap between its words', () => {
		const shown = draw((one) => {
			one.groups = [
				group({
					files: [file('asset-a', { original_filename: 'QuietHarbourDawn.mp4' }), file('asset-b')]
				})
			];
		});
		const name = shown.querySelector('.file .name') as HTMLElement;
		expect(name.textContent).toBe('QuietHarbourDawn.mp4');
		expect(name.querySelectorAll('wbr').length).toBeGreaterThan(0);
		undraw();
	});

	it('calls a length difference of zero what it is, no limit', () => {
		const shown = draw((one) => {
			one.groups = [group()];
		});
		const said = [...shown.querySelectorAll('input')].map((one) => [one.value, one.placeholder]);
		expect(said.flat()).toContain('No limit');
		expect(said.flat()).not.toContain('any');
		undraw();
	});

	it('takes that word from the setting, as the queue answers it', () => {
		const shown = draw((one) => {
			one.groups = [group()];
			one.summary.maxDurationGapWord = 'Any length';
		});
		const said = [...shown.querySelectorAll('input')].map((one) => [one.value, one.placeholder]);
		expect(said.flat()).toContain('Any length');
		expect(said.flat()).not.toContain('No limit');
		undraw();
	});
});
