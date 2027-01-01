import type { Attachment } from 'svelte/attachments';

import { readStroke, SWIPE_DISTANCE, TAKEN_BACK } from '$lib/components/player/swipe';
import { takesTyping } from '$lib/shell/keyboard.svelte';
import { comesToRest } from '$lib/shell/motion.svelte';

interface SheetDrag {
	live: boolean;
	half: boolean;
	close: () => void;
}

const BEGINS = 10;
const PUT_AWAY = 1 / 3;
const LEAST_HALF = 320;
const APART = 48;
const CLICK_AFTER_MS = 400;

const PRESSES = 'button, a, input, select, textarea';
const FIELDS = 'input, select, textarea, [contenteditable="true"], [role="slider"]';

const halfOf = () => Math.max(window.innerHeight / 2, LEAST_HALF);

export function sheetDrag(says: () => SheetDrag): Attachment<HTMLElement> {
	return (head) => {
		const sheet = head.parentElement;
		const { live, half } = says();
		if (!sheet || !live) return;

		type Finger = { x: number; y: number; at: number; pointer: number; furthest: number };
		type Carried = { from: number; full: number };
		let finger: Finger | null = null;
		let carried: Carried | null = null;
		let below = 0;

		sheet.style.removeProperty('translate');
		delete sheet.dataset.sheetAt;
		const ceiling = sheet.style.maxBlockSize;

		const heights = (): Carried => {
			const from = sheet.getBoundingClientRect().height;
			const now = sheet.style.maxBlockSize;
			sheet.style.maxBlockSize = ceiling;
			const full = sheet.getBoundingClientRect().height;
			sheet.style.maxBlockSize = now;
			return { from, full };
		};
		const twoHeights = (full: number) => full - halfOf() > APART;

		const standAt = (where: 'half' | 'full') => {
			sheet.style.removeProperty('translate');
			if (where === 'half') {
				sheet.dataset.sheetAt = 'half';
				sheet.style.maxBlockSize = `max(50dvh, ${LEAST_HALF}px)`;
			} else {
				delete sheet.dataset.sheetAt;
				sheet.style.maxBlockSize = ceiling;
			}
		};

		const settle = (where: 'half' | 'full') => {
			const was = { block: sheet.offsetHeight, y: below };
			standAt(where);
			below = 0;
			comesToRest(sheet, was);
		};

		const follow = ({ from, full }: Carried, dy: number) => {
			const shown = Math.min(from - dy, full);
			const least = Math.min(halfOf(), full);
			below = Math.max(least - shown, 0);
			sheet.style.maxBlockSize = `${Math.max(shown, least)}px`;
			sheet.style.translate = `0 ${below}px`;
		};

		const down = (event: PointerEvent) => {
			finger = null;
			carried = null;
			if (event.pointerType !== 'touch' || !event.isPrimary) return;
			const target = event.target as Element;
			const onHead = head.contains(target);
			if (!onHead && sheet.dataset.sheetAt !== 'half') return;
			const control = target.closest(onHead ? PRESSES : FIELDS);
			if (control && sheet.contains(control)) return;
			const { clientX: x, clientY: y, timeStamp: at, pointerId: pointer } = event;
			finger = { x, y, at, pointer, furthest: 0 };
		};

		const travelled = (event: PointerEvent): number | null => {
			if (finger === null || event.pointerId !== finger.pointer) return null;
			const dx = event.clientX - finger.x;
			const dy = event.clientY - finger.y;
			if (carried === null) {
				if (Math.max(Math.abs(dx), Math.abs(dy)) < BEGINS) return null;
				if (Math.abs(dx) > Math.abs(dy)) {
					finger = null;
					return null;
				}
				carried = heights();
			}
			finger.furthest = Math.max(finger.furthest, dy);
			return dy;
		};

		const move = (event: PointerEvent) => {
			const dy = travelled(event);
			if (dy !== null) follow(carried!, dy);
		};

		const up = (event: PointerEvent) => {
			const dy = travelled(event);
			const from = finger;
			finger = null;
			if (dy === null || from === null) return;
			event.preventDefault();
			event.stopPropagation();
			swallowTheClick(sheet);

			const { from: began, full } = carried!;
			follow(carried!, dy);
			const takenBack = dy > 0 && from.furthest - dy > TAKEN_BACK;
			const flick = takenBack
				? null
				: readStroke(event.clientX - from.x, dy, event.timeStamp - from.at);
			const two = twoHeights(full);
			const steps = two && began > halfOf() + 1;
			const past = dy > Math.max(began * PUT_AWAY, SWIPE_DISTANCE) && !takenBack;
			if (past || (flick === 'down' && !steps)) return says().close();
			if (!two || flick === 'up') return settle('full');
			if (flick === 'down') return settle('half');
			settle(began - dy > (halfOf() + full) / 2 ? 'full' : 'half');
		};

		const drop = () => {
			if (carried) settle(sheet.dataset.sheetAt === 'half' ? 'half' : 'full');
			finger = null;
			carried = null;
		};

		const typing = (event: FocusEvent) => {
			if (sheet.dataset.sheetAt === 'half' && takesTyping(event.target as Element)) settle('full');
		};

		if (half && twoHeights(heights().full)) standAt('half');

		sheet.addEventListener('pointerdown', down);
		sheet.addEventListener('pointermove', move);
		sheet.addEventListener('pointerup', up, true);
		sheet.addEventListener('pointercancel', drop);
		sheet.addEventListener('focusin', typing);
		return () => {
			sheet.removeEventListener('pointerdown', down);
			sheet.removeEventListener('pointermove', move);
			sheet.removeEventListener('pointerup', up, true);
			sheet.removeEventListener('pointercancel', drop);
			sheet.removeEventListener('focusin', typing);
		};
	};
}

function swallowTheClick(sheet: HTMLElement): void {
	const stop = (event: Event) => {
		event.stopPropagation();
		event.preventDefault();
	};
	sheet.addEventListener('click', stop, { capture: true, once: true });
	setTimeout(() => sheet.removeEventListener('click', stop, true), CLICK_AFTER_MS);
}
