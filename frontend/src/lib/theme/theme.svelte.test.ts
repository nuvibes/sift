import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { beforeEach, describe, expect, it, vi } from 'vitest';

const fetchSettingValues = vi.fn();
const saveSettings = vi.fn();

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: (...args: unknown[]) => fetchSettingValues(...args),
	saveSettings: (...args: unknown[]) => saveSettings(...args),
	onSettingsSaved: vi.fn()
}));

const {
	ACCENT_HEX_KEY,
	ACCENT_KEY,
	ACCENT_SWATCHES_KEY,
	BASES,
	BASE_KEY,
	BODY_FACES,
	CUSTOM_ACCENT,
	DEFAULT_CHOICE,
	DISPLAY_FACES,
	FACE_BODY_KEY,
	FACE_DISPLAY_KEY,
	MAX_SWATCHES,
	MIRROR_KEY,
	PAIRINGS,
	mirror,
	pairingOf,
	read,
	theme,
	wornAs
} = await import('./theme.svelte');

const stamped = () => ({
	base: document.documentElement.getAttribute('data-base'),
	accent: document.documentElement.getAttribute('data-accent'),
	faceDisplay: document.documentElement.getAttribute('data-face-display'),
	faceBody: document.documentElement.getAttribute('data-face-body')
});

const stampOf = (choice: {
	base: string;
	accent: string;
	faceDisplay: string;
	faceBody: string;
}) => ({
	base: choice.base,
	accent: choice.accent,
	faceDisplay: choice.faceDisplay,
	faceBody: choice.faceBody
});

const choiceOf = (parts: Partial<typeof DEFAULT_CHOICE>) => ({ ...DEFAULT_CHOICE, ...parts });

beforeEach(() => {
	localStorage.clear();
	fetchSettingValues.mockReset();
	saveSettings.mockReset();
	theme.forget();
	for (const part of ['base', 'accent', 'face-display', 'face-body']) {
		document.documentElement.removeAttribute(`data-${part}`);
	}
	document.documentElement.removeAttribute('style');
});

describe('the theme a person chose', () => {
	it('is written to this browser as well as to the server', async () => {
		saveSettings.mockResolvedValue(undefined);

		await theme.set('accent', 'gold');

		expect(saveSettings).toHaveBeenCalledWith({ [ACCENT_KEY]: 'gold' });
		expect(read().accent).toBe('gold');
		expect(stamped().accent).toBe('gold');
	});

	it('is put back on the page from that copy, without asking the server', () => {
		mirror(
			choiceOf({ base: 'obsidian', accent: 'cyan', faceDisplay: 'geist-mono', faceBody: 'geist' })
		);

		theme.adopt();

		expect(fetchSettingValues).not.toHaveBeenCalled();
		expect(stamped()).toEqual({
			base: 'obsidian',
			accent: 'cyan',
			faceDisplay: 'geist-mono',
			faceBody: 'geist'
		});
	});

	it('reads an older copy that named one pairing as both halves of it', () => {
		localStorage.setItem(MIRROR_KEY, JSON.stringify({ base: 'chrome', face: 'manrope' }));

		theme.adopt();

		expect(stamped()).toEqual({
			base: 'chrome',
			accent: 'blue',
			faceDisplay: 'manrope',
			faceBody: 'public-sans'
		});
	});

	it.each([
		['archivo', 'archivo', 'instrument-sans'],
		['grotesk', 'space-grotesk', 'inter'],
		['geist', 'geist-mono', 'geist'],
		['manrope', 'manrope', 'public-sans']
	])(
		'reads a copy holding the %s family as the face it meant in each role',
		(family, display, body) => {
			localStorage.setItem(MIRROR_KEY, JSON.stringify({ faceDisplay: family, faceBody: family }));

			expect(read().faceDisplay).toBe(display);
			expect(read().faceBody).toBe(body);
		}
	);

	it('stamps the two faces separately, so any pair can be worn', async () => {
		saveSettings.mockResolvedValue(undefined);

		await theme.set('faceDisplay', 'jetbrains-mono');
		await theme.set('faceBody', 'inter');

		expect(saveSettings).toHaveBeenCalledWith({ [FACE_DISPLAY_KEY]: 'jetbrains-mono' });
		expect(saveSettings).toHaveBeenCalledWith({ [FACE_BODY_KEY]: 'inter' });
		expect(stamped().faceDisplay).toBe('jetbrains-mono');
		expect(stamped().faceBody).toBe('inter');
		expect(pairingOf(theme.faceDisplay, theme.faceBody)).toBeNull();
	});

	it('gives way to the server when the two disagree', async () => {
		mirror(
			choiceOf({ base: 'chrome', accent: 'cyan', faceDisplay: 'geist-mono', faceBody: 'geist' })
		);
		theme.adopt();
		fetchSettingValues.mockResolvedValue(
			new Map([
				[BASE_KEY, 'midnight'],
				[ACCENT_KEY, 'red'],
				[FACE_DISPLAY_KEY, 'manrope'],
				[FACE_BODY_KEY, 'sora']
			])
		);

		await theme.load();

		const answered = {
			base: 'midnight',
			accent: 'red',
			faceDisplay: 'manrope',
			faceBody: 'sora'
		};
		expect(stamped()).toEqual(answered);
		expect(stampOf(read())).toEqual(answered);
	});

	it('ignores a name no stylesheet has a rule for', async () => {
		fetchSettingValues.mockResolvedValue(
			new Map([
				[BASE_KEY, 'solarized'],
				[ACCENT_KEY, 'chartreuse'],
				[FACE_DISPLAY_KEY, 'comic'],
				[FACE_BODY_KEY, 'comic'],
				[ACCENT_HEX_KEY, 'burnt umber']
			])
		);

		await theme.load();

		expect(stamped()).toEqual(stampOf(DEFAULT_CHOICE));
		expect(theme.accentHex).toBe(DEFAULT_CHOICE.accentHex);
	});

	it('puts the page back when the server refuses the save', async () => {
		saveSettings.mockRejectedValue(new Error('nope'));

		await expect(theme.set('base', 'chrome')).rejects.toThrow();

		expect(theme.base).toBe('midnight');
		expect(stamped().base).toBe('midnight');
		expect(read().base).toBe('midnight');
	});

	it('survives a browser that will not store anything', () => {
		const refuse = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
			throw new Error('quota');
		});
		try {
			expect(() =>
				mirror(choiceOf({ base: 'chrome', accent: 'red', faceDisplay: 'geist-mono' }))
			).not.toThrow();
		} finally {
			refuse.mockRestore();
		}
	});

	it('reads a corrupted copy as the default rather than throwing', () => {
		localStorage.setItem(MIRROR_KEY, 'not json at all');
		expect(read()).toEqual(DEFAULT_CHOICE);
	});

	it('is dropped when somebody signs out, so the next person does not see it', async () => {
		saveSettings.mockResolvedValue(undefined);
		await theme.set('accent', 'magenta');
		expect(localStorage.getItem(MIRROR_KEY)).toContain('magenta');

		theme.forget();

		expect(localStorage.getItem(MIRROR_KEY)).toBeNull();
		expect(read()).toEqual(DEFAULT_CHOICE);
		expect(stamped()).toEqual(stampOf(DEFAULT_CHOICE));
	});
});

describe('a look chosen somewhere else', () => {
	it("is taken onto the page and into this browser's copy", () => {
		theme.follow({ [BASE_KEY]: 'chrome' });

		expect(theme.base).toBe('chrome');
		expect(stamped().base).toBe('chrome');
		expect(read().base).toBe('chrome');
	});

	it('leaves alone the parts the change did not mention', () => {
		theme.follow({ [BASE_KEY]: 'chrome', [FACE_DISPLAY_KEY]: 'geist-mono' });

		theme.follow({ [ACCENT_KEY]: 'gold' });

		expect(theme.accent).toBe('gold');
		expect(theme.base).toBe('chrome');
		expect(theme.faceDisplay).toBe('geist-mono');
	});

	it('ignores a name no stylesheet has a rule for', () => {
		theme.follow({ [FACE_BODY_KEY]: 'comic sans' });

		expect(theme.faceBody).toBe(DEFAULT_CHOICE.faceBody);
	});

	it('writes nothing when the change was about something else entirely', () => {
		theme.follow({ 'playback.volume': 40 });

		expect(localStorage.getItem(MIRROR_KEY)).toBeNull();
	});
});

describe('an accent that is a colour somebody chose', () => {
	const APP_CSS = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'app.css');

	const ROLES = [
		'--p-accent',
		'--p-accent-hover',
		'--p-accent-text',
		'--p-accent-bg',
		'--p-accent-ring-line'
	];

	function wearMidnight(): void {
		const css = readFileSync(APP_CSS, 'utf8').replace(/\/\*[\s\S]*?\*\//g, ' ');
		const block = /:root,\s*\[data-base='midnight'\]\s*\{([^}]*)\}/.exec(css);
		expect(block, 'the midnight base is not in app.css under that selector').not.toBeNull();
		for (const name of ['--p-bg', '--p-surface-3', '--p-surface-4']) {
			const found = new RegExp(`${name}\\s*:\\s*([^;]+);`).exec(block![1]);
			expect(found, `${name} is not declared there`).not.toBeNull();
			document.documentElement.style.setProperty(name, found![1].trim());
		}
	}

	const colour = (red: number, green: number, blue: number): string =>
		'#' + [red, green, blue].map((one) => one.toString(16).padStart(2, '0')).join('');

	const painted = () =>
		Object.fromEntries(
			ROLES.map((role) => [role, document.documentElement.style.getPropertyValue(role)])
		);

	it("moves the browser's own bar to the canvas in force, and leaves it without one", () => {
		document.head.insertAdjacentHTML('beforeend', '<meta name="theme-color" content="unset" />');
		const bar = document.querySelector('meta[name="theme-color"]')!;
		document.documentElement.style.removeProperty('--p-bg');

		theme.apply();
		expect(bar.getAttribute('content')).toBe('unset');

		wearMidnight();
		theme.apply();
		expect(bar.getAttribute('content')).toBe(
			document.documentElement.style.getPropertyValue('--p-bg')
		);
		bar.remove();
	});

	it('paints the five roles, and takes them off when one of the six is chosen again', async () => {
		saveSettings.mockResolvedValue(undefined);
		wearMidnight();

		await theme.set('accentHex', colour(122, 76, 214));
		await theme.set('accent', CUSTOM_ACCENT);

		for (const [role, value] of Object.entries(painted())) {
			expect(value, `${role} was not painted`).toMatch(/^#[0-9a-f]{6}$/);
		}
		expect(JSON.parse(localStorage.getItem(MIRROR_KEY) ?? '{}').custom).not.toBeNull();

		await theme.set('accent', 'gold');

		for (const [role, value] of Object.entries(painted())) {
			expect(value, `${role} outlived the accent it belonged to`).toBe('');
		}
	});

	it('is shown while it is being chosen, without being saved or remembered', async () => {
		saveSettings.mockResolvedValue(undefined);
		wearMidnight();
		await theme.set('accent', CUSTOM_ACCENT);
		saveSettings.mockClear();
		localStorage.removeItem(MIRROR_KEY);

		theme.preview(colour(214, 76, 122));

		for (const [role, value] of Object.entries(painted())) {
			expect(value, `${role} was not painted`).toMatch(/^#[0-9a-f]{6}$/);
		}
		expect(saveSettings, 'a colour being tried was sent to the server').not.toHaveBeenCalled();
		expect(localStorage.getItem(MIRROR_KEY), 'a colour being tried was remembered').toBeNull();
		expect(theme.accentHex, 'a colour being tried became the choice').toBe('');
	});

	it('still saves the colour when the drag it was previewing ends', async () => {
		saveSettings.mockResolvedValue(undefined);
		wearMidnight();
		await theme.set('accent', CUSTOM_ACCENT);
		saveSettings.mockClear();

		const chosen = colour(214, 76, 122);
		theme.preview(chosen);
		await theme.set('accentHex', chosen);

		expect(saveSettings).toHaveBeenCalledWith({ 'appearance.theme_accent_hex': chosen });
		expect(theme.accentHex).toBe(chosen);
	});

	it('paints nothing while one of the six is the accent in force', async () => {
		saveSettings.mockResolvedValue(undefined);
		wearMidnight();
		await theme.set('accent', 'gold');

		theme.preview(colour(214, 76, 122));

		for (const value of Object.values(painted())) expect(value).toBe('');
	});

	it('leaves the named accent in force when the colour is not a colour', async () => {
		saveSettings.mockResolvedValue(undefined);
		wearMidnight();

		await theme.set('accent', CUSTOM_ACCENT);

		expect(theme.accentHex).toBe('');
		for (const value of Object.values(painted())) expect(value).toBe('');
	});
});

describe('the faces and the pairings', () => {
	const APP_CSS = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'app.css');
	const css = () => readFileSync(APP_CSS, 'utf8').replace(/\/\*[\s\S]*?\*\//g, ' ');
	const ruled = (attribute: string) =>
		new Set([...css().matchAll(new RegExp(`\\[${attribute}='([^']+)'\\]`, 'g'))].map((m) => m[1]));

	it('names every face in the stylesheet, each on its own attribute, and nothing else', () => {
		expect([...ruled('data-face-display')].sort()).toEqual([...DISPLAY_FACES].sort());
		expect([...ruled('data-face-body')].sort()).toEqual([...BODY_FACES].sort());
		expect([...ruled('data-base')].sort()).toEqual([...BASES].sort());
	});

	it('offers each face once, and no name in both menus', () => {
		expect(new Set(DISPLAY_FACES).size).toBe(DISPLAY_FACES.length);
		expect(new Set(BODY_FACES).size).toBe(BODY_FACES.length);
		const both = DISPLAY_FACES.filter((face) => (BODY_FACES as readonly string[]).includes(face));
		expect(both).toEqual([]);
	});

	it('builds every pairing from one face of each role, the default first', () => {
		for (const pairing of PAIRINGS) {
			expect(DISPLAY_FACES).toContain(pairing.display);
			expect(BODY_FACES).toContain(pairing.body);
			expect(pairingOf(pairing.display, pairing.body)).toBe(pairing);
		}
		expect(PAIRINGS[0]).toEqual({
			display: DEFAULT_CHOICE.faceDisplay,
			body: DEFAULT_CHOICE.faceBody
		});
		expect(PAIRINGS).toContainEqual({ display: 'jetbrains-mono', body: 'sora' });
		expect(PAIRINGS).toContainEqual({ display: 'space-grotesk', body: 'dm-sans' });
	});

	it("reads a family's name from the server as the face it meant", async () => {
		fetchSettingValues.mockResolvedValue(
			new Map([
				[FACE_DISPLAY_KEY, 'grotesk'],
				[FACE_BODY_KEY, 'grotesk']
			])
		);

		await theme.load();

		expect(stamped().faceDisplay).toBe('space-grotesk');
		expect(stamped().faceBody).toBe('inter');
	});
});

describe('the colours somebody kept', () => {
	const APP_CSS = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'app.css');

	function wearMidnight(): void {
		const css = readFileSync(APP_CSS, 'utf8').replace(/\/\*[\s\S]*?\*\//g, ' ');
		const block = /:root,\s*\[data-base='midnight'\]\s*\{([^}]*)\}/.exec(css);
		expect(block).not.toBeNull();
		for (const name of ['--p-bg', '--p-surface-3', '--p-surface-4']) {
			const found = new RegExp(`${name}\\s*:\\s*([^;]+);`).exec(block![1]);
			document.documentElement.style.setProperty(name, found![1].trim());
		}
	}

	const colour = (red: number, green: number, blue: number): string =>
		'#' + [red, green, blue].map((one) => one.toString(16).padStart(2, '0')).join('');

	const colours = (count: number) =>
		Array.from({ length: count }, (_, index) => colour(20 + index * 20, 90, 200));

	it('are at most ten', () => {
		expect(MAX_SWATCHES).toBe(10);
	});

	it('are read from the server, each a colour, once, in one spelling, ten at most', async () => {
		const first = colour(122, 76, 214);
		fetchSettingValues.mockResolvedValue(
			new Map<string, unknown>([
				[
					ACCENT_SWATCHES_KEY,
					[first.toUpperCase(), 'burnt umber', first, 16, ...colours(MAX_SWATCHES)]
				]
			])
		);

		await theme.load();

		expect(theme.swatches[0]).toBe(first);
		expect(theme.swatches).toHaveLength(MAX_SWATCHES);
		expect(new Set(theme.swatches).size).toBe(MAX_SWATCHES);
	});

	it('keep the custom colour in force at the end of the row, once', async () => {
		saveSettings.mockResolvedValue(undefined);
		const first = colour(122, 76, 214);
		const second = colour(30, 160, 120);
		await theme.set('accentHex', first);
		expect(await theme.keep()).toBe('kept');
		await theme.set('accentHex', second);
		expect(await theme.keep()).toBe('kept');

		expect(theme.swatches).toEqual([first, second]);
		expect(saveSettings).toHaveBeenLastCalledWith({ [ACCENT_SWATCHES_KEY]: [first, second] });

		saveSettings.mockClear();
		expect(await theme.keep()).toBe('already');
		expect(saveSettings).not.toHaveBeenCalled();
	});

	it('refuse an eleventh without asking the server, and keep the ten', async () => {
		saveSettings.mockResolvedValue(undefined);
		theme.follow({ [ACCENT_SWATCHES_KEY]: colours(MAX_SWATCHES) });
		await theme.set('accentHex', colour(250, 240, 150));
		saveSettings.mockClear();

		expect(await theme.keep()).toBe('full');

		expect(saveSettings).not.toHaveBeenCalled();
		expect(theme.swatches).toEqual(colours(MAX_SWATCHES));
	});

	it('are put back when the server refuses the row', async () => {
		saveSettings.mockResolvedValue(undefined);
		await theme.set('accentHex', colour(122, 76, 214));
		saveSettings.mockRejectedValue(new Error('refused'));

		await expect(theme.keep()).rejects.toThrow('refused');

		expect(theme.swatches).toEqual([]);
	});

	it('are worn through the one path a custom colour takes, and painted as it is', async () => {
		saveSettings.mockResolvedValue(undefined);
		wearMidnight();
		const kept = colour(250, 240, 150);
		theme.follow({ [ACCENT_SWATCHES_KEY]: [kept] });

		await theme.wear(kept);

		expect(saveSettings).toHaveBeenNthCalledWith(1, { [ACCENT_HEX_KEY]: kept });
		expect(saveSettings).toHaveBeenNthCalledWith(2, { [ACCENT_KEY]: CUSTOM_ACCENT });
		expect([theme.accent, theme.accentHex]).toEqual([CUSTOM_ACCENT, kept]);
		const worn = wornAs(kept);
		expect(worn).not.toBeNull();
		expect(document.documentElement.style.getPropertyValue('--p-accent')).toBe(worn!.accent);
		expect(worn!.accent).not.toBe(kept);
	});

	it('come out with Undo putting one back where it was, and the accent in force stays', async () => {
		saveSettings.mockResolvedValue(undefined);
		const row = colours(4);
		theme.follow({ [ACCENT_SWATCHES_KEY]: row });
		await theme.wear(row[2]);

		expect(await theme.unkeep(row[2])).toBe(2);
		expect(theme.swatches).toEqual([row[0], row[1], row[3]]);
		expect(theme.accentHex).toBe(row[2]);
		expect(await theme.unkeep(row[2])).toBe(-1);

		await theme.keepAt(row[2], 2);
		expect(theme.swatches).toEqual(row);
		expect(saveSettings).toHaveBeenLastCalledWith({ [ACCENT_SWATCHES_KEY]: row });
	});

	it('move one place along the row, and nowhere past either end', async () => {
		saveSettings.mockResolvedValue(undefined);
		const row = colours(3);
		theme.follow({ [ACCENT_SWATCHES_KEY]: row });

		await theme.move(row[0], 1);
		expect(theme.swatches).toEqual([row[1], row[0], row[2]]);
		await theme.move(row[2], -1);
		expect(theme.swatches).toEqual([row[1], row[2], row[0]]);

		saveSettings.mockClear();
		await theme.move(row[1], -1);
		await theme.move(row[0], 1);
		expect(saveSettings).not.toHaveBeenCalled();
	});

	it('follow a change made in another window without writing the look', () => {
		const row = colours(2);
		theme.follow({ [ACCENT_SWATCHES_KEY]: row });

		expect(theme.swatches).toEqual(row);
		expect(localStorage.getItem(MIRROR_KEY)).toBeNull();
	});
});
