import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount } from 'svelte';
import MediaStage from './MediaStage.svelte';
import stageSource from './MediaStage.svelte?raw';
import StageHarness from './StageHarness.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
});

const picture = createRawSnippet(() => ({
	render: () => '<img alt="" src="/api/assets/a/stream" />'
}));

function render(props: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	mount(MediaStage, { target: host, props: { media: picture, ...props } });
	flushSync();
	return host.querySelector('.stage') as HTMLElement;
}

describe('the frame itself', () => {
	it('is one element, whatever is put inside it', () => {
		const stage = render();

		expect(stage).not.toBeNull();
		expect(stage.querySelector('img')).not.toBeNull();
	});

	it('is a fixed shape rather than one the picture decides', () => {
		const stage = render();

		expect(stage.style.length === 0 || !stage.style.height).toBe(true);
		expect(stage.className).toContain('stage');
	});
});

describe('fullscreen, which is the whole reason the frame is shared', () => {
	function withProbe(): HTMLElement {
		host = document.createElement('div');
		document.body.append(host);
		mount(StageHarness, { target: host });
		flushSync();
		return host.querySelector('.stage') as HTMLElement;
	}

	it('hands the media a way to reach the frame', () => {
		const stage = withProbe();

		expect(stage.querySelector('.probe-has-frame')?.textContent).toBe('yes');
	});

	it('asks the browser for the STAGE, and nothing narrower', () => {
		const stage = withProbe();
		const request = vi.fn();
		stage.requestFullscreen = request;

		(stage.querySelector('.probe-fullscreen') as HTMLElement).click();
		flushSync();

		expect(request).toHaveBeenCalledOnce();
	});

	it('and asks to leave rather than to enter when it is already there', () => {
		const stage = withProbe();
		const exit = vi.fn();
		document.exitFullscreen = exit;
		Object.defineProperty(document, 'fullscreenElement', { value: stage, configurable: true });

		(stage.querySelector('.probe-fullscreen') as HTMLElement).click();
		flushSync();

		expect(exit).toHaveBeenCalledOnce();
		Object.defineProperty(document, 'fullscreenElement', { value: null, configurable: true });
	});

	it('fills the window with a picture where the browser lets nothing fill the screen, and leaves on the next press', () => {
		Object.defineProperty(document, 'fullscreenEnabled', { value: false, configurable: true });
		const stage = withProbe();
		const press = () => {
			(stage.querySelector('.probe-fullscreen') as HTMLElement).click();
			flushSync();
		};

		press();
		expect(stage.classList.contains('filling')).toBe(true);
		expect(stage.querySelector('.probe-fullscreen')?.textContent?.trim()).toBe('leave');

		press();
		expect(stage.classList.contains('filling')).toBe(false);
		expect(stage.querySelector('.probe-fullscreen')?.textContent?.trim()).toBe('enter');
		Object.defineProperty(document, 'fullscreenEnabled', { value: undefined, configurable: true });
	});
});

describe('one clip for the frame and its bar', () => {
	const source = stageSource.replace(/\/\*[\s\S]*?\*\//g, '');
	const rules = [...source.matchAll(/([^{}]*)\{([^}]*)\}/g)].map(([, selector, body]) => ({
		selector: selector.trim(),
		body
	}));

	it('clips the frame once, cutting the picture and the frost on one edge', () => {
		const frame = rules.find(({ selector }) => /(^|\n)\s*\.stage$/.test(selector));
		expect(frame?.body).toMatch(/clip-path:\s*inset\(0 round var\(--frame-corner\)\)/);
		expect(
			rules.filter(({ selector, body }) => selector.includes('player-bar') && /radius/.test(body)),
			'the bar rounds or squares itself again'
		).toEqual([]);
	});

	it('takes the clip off wherever the frame goes square', () => {
		const square = rules.filter(({ body }) => /clip-path:\s*none/.test(body));
		const selectors = square.map(({ selector }) => selector).join(' ');
		expect(selectors).toContain('.stage:fullscreen');
		expect(selectors).toContain('.stage.fullscreen');
		expect(selectors).toContain('.stage.filling');
	});

	it('stills the bar only for reduced motion, so it fades for everyone else', () => {
		const stilled = rules.filter(
			({ selector, body }) => /transition:\s*none/.test(body) && selector.includes('player-')
		);
		expect(stilled.length).toBeGreaterThan(0);
		for (const { selector } of stilled) {
			for (const one of selector.split(',')) {
				expect(one, 'a stilled bar without the reduced-motion prefix').toContain(
					"data-motion='reduce'"
				);
			}
		}
	});
});

const word = createRawSnippet(() => ({ render: () => '<span>note</span>' }));

describe('a notice over the picture', () => {
	it('is not drawn when there is nothing to say', () => {
		const stage = render();

		expect(stage.querySelector('.notice')).toBeNull();
	});

	function movePointerOver(element: HTMLElement) {
		element.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		flushSync();
	}

	function withHover(body: () => void) {
		vi.useFakeTimers();
		vi.stubGlobal('matchMedia', (query: string) => ({
			matches: query.includes('hover'),
			media: query
		}));
		try {
			body();
		} finally {
			vi.useRealTimers();
			vi.unstubAllGlobals();
		}
	}

	it('goes away on its own once nothing is holding it up', () => {
		withHover(() => {
			const stage = render({ notice: word });
			const notice = stage.querySelector('.notice') as HTMLElement;

			movePointerOver(stage);
			expect(notice.classList.contains('up'), 'down before the clock has run').toBe(true);

			vi.advanceTimersByTime(20_000);
			flushSync();

			expect(notice.classList.contains('up')).toBe(false);
		});
	});

	it('comes back on the same wake that brings the bar back', () => {
		withHover(() => {
			const stage = render({ notice: word });
			const notice = stage.querySelector('.notice') as HTMLElement;
			movePointerOver(stage);
			vi.advanceTimersByTime(20_000);
			flushSync();
			expect(notice.classList.contains('up'), 'never went down to come back from').toBe(false);

			movePointerOver(stage);

			expect(notice.classList.contains('up')).toBe(true);
			expect(stage.classList.contains('resting'), 'the bar did not come back with it').toBe(false);
		});
	});

	it('rests for longer than the bar does', () => {
		const bar = Number(/const IDLE_MS = (\d+)/.exec(stageSource)?.[1]);
		const rest = Number(/const NOTICE_IDLE_MS = (\d+)/.exec(stageSource)?.[1]);

		expect(bar).toBeGreaterThan(0);
		expect(rest).toBeGreaterThan(bar);

		const wake = /function wake\(\)[\s\S]*?\n\t\}/.exec(stageSource)?.[0] ?? '';
		expect(wake).toContain('IDLE_MS');
		expect(wake).toContain('NOTICE_IDLE_MS');
	});

	it('does not fade out from under a pointer resting on it', () => {
		withHover(() => {
			const stage = render({ notice: word });
			const notice = stage.querySelector('.notice') as HTMLElement;

			movePointerOver(stage);
			notice.dispatchEvent(new Event('pointerenter'));
			flushSync();
			vi.advanceTimersByTime(20_000);
			flushSync();

			expect(notice.classList.contains('up')).toBe(true);
		});
	});
});

describe('a finger lifting off the picture', () => {
	function leave(stage: HTMLElement, pointerType: string) {
		stage.dispatchEvent(new PointerEvent('pointerenter', { pointerType }));
		stage.dispatchEvent(new PointerEvent('pointerleave', { pointerType }));
	}

	it('keeps the controls for a finger and lets them go for a mouse', () => {
		vi.useFakeTimers();
		try {
			const stage = render();
			leave(stage, 'touch');
			vi.advanceTimersByTime(1500);
			flushSync();
			expect(stage.classList.contains('resting')).toBe(false);

			leave(stage, 'mouse');
			vi.advanceTimersByTime(1500);
			flushSync();
			expect(stage.classList.contains('resting')).toBe(true);
		} finally {
			vi.useRealTimers();
		}
	});
});

describe('a menu the controls opened', () => {
	function withProbe(): HTMLElement {
		host = document.createElement('div');
		document.body.append(host);
		mount(StageHarness, { target: host });
		flushSync();
		return host.querySelector('.stage') as HTMLElement;
	}

	function press(stage: HTMLElement, probe: string) {
		(stage.querySelector(probe) as HTMLElement).click();
		flushSync();
	}

	function leave(stage: HTMLElement) {
		stage.dispatchEvent(new PointerEvent('pointerenter', { pointerType: 'mouse' }));
		stage.dispatchEvent(new PointerEvent('pointerleave', { pointerType: 'mouse' }));
	}

	it('keeps the controls after the pointer leaves, and lets them go once it has closed', () => {
		vi.useFakeTimers();
		try {
			const stage = withProbe();
			press(stage, '.probe-keep');
			leave(stage);
			vi.advanceTimersByTime(20_000);
			flushSync();
			expect(stage.classList.contains('resting'), 'the bar went from under its menu').toBe(false);

			press(stage, '.probe-release');
			leave(stage);
			vi.advanceTimersByTime(1500);
			flushSync();
			expect(stage.classList.contains('resting'), 'the bar stayed with nothing open').toBe(true);
		} finally {
			vi.useRealTimers();
		}
	});

	it('keeps the controls through a pointer that moves and then rests', () => {
		vi.useFakeTimers();
		vi.stubGlobal('matchMedia', (query: string) => ({
			matches: query.includes('hover'),
			media: query
		}));
		try {
			const stage = withProbe();
			press(stage, '.probe-keep');
			stage.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
			vi.advanceTimersByTime(20_000);
			flushSync();
			expect(stage.classList.contains('resting')).toBe(false);

			press(stage, '.probe-release');
			vi.advanceTimersByTime(20_000);
			flushSync();
			expect(stage.classList.contains('resting'), 'the idle clock never came back').toBe(true);
		} finally {
			vi.useRealTimers();
			vi.unstubAllGlobals();
		}
	});
});

describe("a phone's controls", () => {
	let stage: HTMLElement;

	beforeEach(() => {
		vi.useFakeTimers();
		phoneWidth.yes = true;
		host = document.createElement('div');
		document.body.append(host);
		mount(StageHarness, { target: host });
		flushSync();
		stage = host.querySelector('.stage') as HTMLElement;
	});
	afterEach(() => {
		vi.useRealTimers();
		phoneWidth.yes = false;
	});

	const press = (what: string) => {
		(stage.querySelector(`.probe-${what}`) as HTMLElement).click();
		flushSync();
	};
	const after = (ms: number) => {
		vi.advanceTimersByTime(ms);
		flushSync();
		return stage.classList.contains('resting');
	};
	const touch = (type: string, pointerType = 'touch') => {
		stage.dispatchEvent(new PointerEvent(type, { pointerType, bubbles: true }));
		flushSync();
	};

	it('go three seconds into a clip that plays, and come back as it stops', () => {
		press('plays');
		expect(after(2999)).toBe(false);
		expect(after(1)).toBe(true);
		press('stops');
		expect(after(60_000)).toBe(false);
	});

	it('stay over anything that is not playing', () => {
		press('wake');
		expect(after(60_000)).toBe(false);
	});

	it('are not brought back or sent off by a finger on its way across', () => {
		press('plays');
		after(3000);
		for (const type of ['pointerenter', 'pointermove', 'pointerleave']) touch(type);
		expect(stage.classList.contains('resting')).toBe(true);
		press('wake');
		touch('pointerleave');
		expect(after(2000)).toBe(false);
		touch('pointermove', 'mouse');
		expect(after(2999)).toBe(false);
	});

	it('are put away by a tap on a picture, and are back for a clip that plays after it', () => {
		press('aside');
		expect(stage.hasAttribute('data-alone')).toBe(true);
		expect(after(0), 'the controls with the rest').toBe(true);
		press('plays');
		expect(stage.hasAttribute('data-alone')).toBe(false);
		expect(after(0)).toBe(false);
		press('aside');
		press('aside');
		expect(stage.hasAttribute('data-alone')).toBe(false);
	});

	it('are left to the pointer in a wide window', () => {
		phoneWidth.yes = false;
		press('plays');
		expect(after(60_000)).toBe(false);
	});
});
