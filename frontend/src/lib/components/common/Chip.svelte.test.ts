import { readFileSync } from 'node:fs';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import chipSource from './Chip.svelte?raw';
import { resolve } from 'node:path';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';

const remembered = vi.hoisted(() => ({ skipped: false, stopped: 0 }));

vi.mock('$lib/shell/interface-state.svelte', () => ({
	recallInterfaceState: async () => {},
	chipRemoveSkipped: () => remembered.skipped,
	skipChipRemoveConfirm: () => {
		remembered.stopped += 1;
	}
}));

import Chip from './Chip.svelte';

const WHO = 'Marla Quist';

const label = createRawSnippet(() => ({ render: () => `<span>${WHO}</span>` }));

let host: HTMLElement | undefined;
let mounted: Record<string, unknown> | undefined;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = undefined;
	host?.remove();
	host = undefined;
});

function render(props: Record<string, unknown>) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(Chip, {
		target: host,
		props: { children: label, ...props }
	}) as Record<string, unknown>;
	return host.querySelector('.chip') as HTMLElement;
}

describe('in a place narrower than its words', () => {
	it('stays on one line, and only the label gives way', async () => {
		const lead = createRawSnippet(() => ({ render: () => '<span class="field">filetype:</span>' }));
		const chip = render({ lead });
		applyStyles(chipSource, chip);
		try {
			const body = chip.querySelector<HTMLElement>('.body')!;
			expect(getComputedStyle(body).whiteSpace).toBe('nowrap');
			expect(getComputedStyle(body.querySelector('.field')!).flexShrink).toBe('0');
			const words = getComputedStyle(body.querySelector('.label')!);
			expect(words.flexShrink).toBe('1');
			expect(words.minInlineSize).toBe('0px');
			expect(words.textOverflow).toBe('ellipsis');
		} finally {
			removeStyles();
		}
	});
});

describe('a chip with a picture', () => {
	it('draws it inside the chip body, so the chip is what decides how tall it is', () => {
		const chip = render({ picture: { src: '/api/people/p-1/cover', name: WHO } });

		const shot = chip.querySelector('.shot');
		expect(shot).not.toBeNull();
		expect(shot?.closest('.body')).not.toBeNull();
		expect(shot?.getAttribute('style')).toBeNull();
	});

	it('is the same chip whether or not it has one', () => {
		const bare = render({});
		expect(bare.classList.contains('md')).toBe(true);
		unmount(mounted as Record<string, unknown>);
		mounted = undefined;
		host?.remove();

		const withFace = render({ picture: { src: '/api/people/p-1/cover', name: WHO } });
		expect(withFace.classList.contains('md')).toBe(true);
		expect(withFace.querySelector('.shot')).not.toBeNull();
	});

	it('keeps the cross OUTSIDE the link, where a browser will leave it alone', () => {
		const chip = render({
			picture: { src: '/api/people/p-1/cover', name: WHO },
			href: '/people/p-1',
			onremove: () => {},
			removeLabel: `Remove ${WHO} from this file`
		});

		const cross = chip.querySelector(`[aria-label="Remove ${WHO} from this file"]`);
		expect(cross).not.toBeNull();
		expect(cross?.closest('a')).toBeNull();
		expect(chip.querySelector('a.body .shot')).not.toBeNull();
	});
});

describe('a cross that asks first', () => {
	function cross(chip: HTMLElement): HTMLButtonElement {
		const found = chip.querySelector<HTMLButtonElement>('.remove');
		if (!found) throw new Error('the chip has no cross');
		return found;
	}

	function press(button: HTMLElement) {
		button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
		flushSync();
	}

	it('removes immediately when nothing was handed in, which is what a filter token does', () => {
		remembered.skipped = false;
		const removed = vi.fn();
		const chip = render({ onremove: removed, removeLabel: 'Remove this filter' });

		press(cross(chip));

		expect(removed).toHaveBeenCalledTimes(1);
		expect(document.querySelector('[role="alertdialog"]')).toBeNull();
	});

	it('asks before it removes, and has not removed anything while it is asking', () => {
		remembered.skipped = false;
		const removed = vi.fn();
		const chip = render({
			onremove: removed,
			removeLabel: `Remove ${WHO} from this file`,
			confirm: { what: WHO }
		});

		press(cross(chip));

		expect(removed, 'it removed and asked afterwards').not.toHaveBeenCalled();
		expect(document.body.textContent).toContain(`Remove ${WHO} from this file?`);
	});

	it('names the thing and the file once, in the title', () => {
		remembered.skipped = false;
		const chip = render({
			onremove: () => {},
			removeLabel: 'Remove from the Collection Keepers',
			confirm: { what: 'the Collection Keepers', file: 'pier.mp4' }
		});

		press(cross(chip));

		const said = document.querySelector('[role="alertdialog"]')?.textContent ?? '';
		expect(said).toContain('Remove the Collection Keepers from pier.mp4?');
		expect(said.split('Keepers')).toHaveLength(2);
	});

	it('says what else goes, under its own sentence', () => {
		remembered.skipped = false;
		const chip = render({
			onremove: () => {},
			removeLabel: `Remove ${WHO} from this file`,
			confirm: { what: WHO, also: 'This also clears something.' }
		});

		press(cross(chip));

		const said = document.querySelector('[role="alertdialog"]')?.textContent;
		expect(said).toContain("This doesn't delete or move the file.");
		expect(said).toContain('This also clears something.');
	});

	it('puts the thing itself on the question, as a link to its own page', () => {
		remembered.skipped = false;
		const chip = render({
			onremove: () => {},
			removeLabel: `Remove ${WHO} from this file`,
			confirm: { what: WHO, where: '/people/p-1' }
		});

		press(cross(chip));

		const sheet = document.querySelector('[role="alertdialog"]');
		const opens = sheet?.querySelector<HTMLAnchorElement>('a[href="/people/p-1"]');
		expect(opens, 'the thing on the question does not open').not.toBeNull();
		expect(opens?.textContent).toContain(WHO);
		expect(sheet?.querySelector('.remove')).toBeNull();
	});

	it('leaves the question in words for a thing with no page to open', () => {
		remembered.skipped = false;
		const chip = render({
			onremove: () => {},
			removeLabel: 'Remove it from this file',
			confirm: { what: 'A site that is gone' }
		});

		press(cross(chip));

		const sheet = document.querySelector('[role="alertdialog"]');
		expect(sheet?.textContent).toContain('A site that is gone');
		expect(sheet?.querySelector('a')).toBeNull();
	});

	it('shuts the question when the link out of it is followed', async () => {
		remembered.skipped = false;
		const chip = render({
			onremove: () => {},
			removeLabel: `Remove ${WHO} from this file`,
			confirm: { what: WHO, where: '/people/p-1' }
		});
		press(cross(chip));

		const opens = document.querySelector<HTMLAnchorElement>(
			'[role="alertdialog"] a[href="/people/p-1"]'
		);
		opens?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
		flushSync();

		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="alertdialog"]')).toBeNull();
		});
	});

	it('holds no room for the cross at rest, so the name gets the whole chip', () => {
		const chip = render({ onremove: () => {}, removeLabel: 'Remove it' });
		expect(cross(chip), 'the chip has no cross to hold room for').not.toBeNull();

		const source = readFileSync(resolve('src/lib/components/common/Chip.svelte'), 'utf8');
		const dressing = source
			.slice(source.indexOf('\t.remove {', source.indexOf('</script>')))
			.replace(/\/\*[\s\S]*?\*\//g, '');
		expect(dressing).toContain('inline-size: 0;');
		expect(dressing).not.toContain('display: none');
		expect(dressing).toContain('.chip:focus-within .remove');
	});

	it('removes immediately for an account that has said to stop asking', () => {
		remembered.skipped = true;
		const removed = vi.fn();
		const chip = render({
			onremove: removed,
			removeLabel: `Remove ${WHO} from this file`,
			confirm: { what: WHO }
		});

		press(cross(chip));

		expect(removed).toHaveBeenCalledTimes(1);
		remembered.skipped = false;
	});
});

describe('a chip that opens a menu', () => {
	it('spreads the menu wiring onto its own button rather than a span', () => {
		const opened = vi.fn();
		const chip = render({
			tone: 'outline',
			icon: 'add',
			trigger: { onclick: opened, 'aria-expanded': 'false', 'aria-haspopup': 'menu' }
		});

		const body = chip.querySelector('.body') as HTMLButtonElement;
		expect(body.tagName).toBe('BUTTON');
		expect(body.getAttribute('aria-haspopup')).toBe('menu');
		expect(body.getAttribute('aria-expanded')).toBe('false');

		body.click();
		flushSync();
		expect(opened).toHaveBeenCalledTimes(1);
	});

	it('reads as pressable, which is what a door is', () => {
		const chip = render({ tone: 'outline', trigger: { onclick: () => {} } });

		expect(chip.classList.contains('pressable')).toBe(true);
		expect(chip.classList.contains('outline')).toBe(true);
	});

	it('draws the outline tone with a DASHED line, which is what says it is a slot', () => {
		const css = readFileSync(resolve('src/lib/components/common/Chip.svelte'), 'utf8');
		const rule = css.slice(css.indexOf('.chip.outline {'));
		expect(rule.slice(0, rule.indexOf('}'))).toContain('border-style: dashed');
	});
});
