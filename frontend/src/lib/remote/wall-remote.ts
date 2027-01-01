// SPDX-License-Identifier: AGPL-3.0-or-later
import { clipTheStretch } from '$lib/edit/edit.svelte';
import { LAYOUTS, type LayoutId } from '$lib/theater/layouts';
import { pressShuffle } from '$lib/theater/orders';
import { presets } from '$lib/theater/presets.svelte';
import type { Cell } from '$lib/theater/cell.svelte';
import type { Wall } from '$lib/theater/wall.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { Actions, TheaterAction } from '$lib/shell/shortcuts';
import type { ScreenState } from './offer.svelte';

function drawn(wall: Wall): Cell | undefined {
	return wall.cells[Math.min(wall.focused, wall.cells.length - 1)];
}

function savable(cell: Cell | undefined): cell is Cell {
	return (
		cell !== undefined &&
		cell.playing !== null &&
		cell.loop.owns(cell.playing.id) &&
		cell.loop.running &&
		cell.loop.a !== null &&
		cell.loop.b !== null
	);
}

let saving = false;

async function saveTheLoop(cell: Cell): Promise<void> {
	const file = cell.playing;
	const from = cell.loop.a;
	const to = cell.loop.b;
	if (saving || file === null || from === null || to === null) return;
	saving = true;
	try {
		const startMs = Math.round(from * 1000);
		const cut = await clipTheStretch(file.id, startMs, Math.round(to * 1000) - startMs, {
			asLoop: true
		});
		toasts.show(cut.made ? 'Saving the part you marked as a Loop' : cut.because, {
			tone: cut.made ? 'success' : 'error'
		});
	} finally {
		saving = false;
	}
}

export function wallPresses(wall: Wall): Actions<TheaterAction> {
	return {
		'theater.seekTo': ({ key, value }) => {
			const cell = drawn(wall);
			if (key !== null || value === null || !cell?.seek) return false;
			cell.seek(Math.min(value, cell.duration || value));
			return true;
		},
		'theater.volumeTo': ({ key, value }) => {
			if (key !== null || value === null) return false;
			wall.addressed.forEach((cell) => (cell.volume = Math.min(100, Math.max(0, value))));
			return true;
		},
		'theater.shuffle': ({ key, value }) => {
			const cell = drawn(wall);
			if (key !== null || value === null || cell === undefined) return false;
			const shuffling = cell.ordering === 'shuffle';
			if (shuffling !== (value === 1)) pressShuffle(wall.addressed, shuffling);
			return true;
		},
		'theater.saveLoop': ({ key }) => {
			const cell = drawn(wall);
			if (key !== null || !savable(cell)) return false;
			void saveTheLoop(cell);
			return true;
		},
		'theater.random': ({ key }) => {
			if (key !== null || wall.addressed.length === 0) return false;
			wall.addressed.forEach((cell) => void cell.somethingElse());
			return true;
		},
		'theater.quality': ({ key, value }) => {
			const cell = drawn(wall);
			const rungs = cell?.plan?.qualities ?? [];
			const rung = value === null || rungs.length < 2 ? undefined : rungs[value];
			if (key !== null || !rung || !cell?.changeQuality) return false;
			cell.changeQuality(rung);
			return true;
		},
		'theater.solo': ({ key }) => {
			if (key !== null || wall.cells.length === 0) return false;
			wall.solo(Math.min(wall.focused, wall.cells.length - 1));
			return true;
		},
		'theater.timer': ({ key, value }) => {
			if (key !== null || value === null) return false;
			wall.addressed.forEach((cell) => (cell.timerSeconds = value > 0 ? value : null));
			return true;
		},
		'theater.layout': ({ key, value }) => {
			const layout = value === null ? undefined : LAYOUTS[value];
			if (key !== null || layout === undefined) return false;
			wall.setLayout(layout.id as LayoutId);
			return true;
		},
		'theater.preset': ({ key, value }) => {
			const kept = value === null ? undefined : presets.items[value];
			if (key !== null || kept === undefined) return false;
			wall.adopt(kept);
			return true;
		}
	};
}

let askedForPresets = false;

export function wallState(wall: Wall): Partial<ScreenState> {
	if (!askedForPresets) {
		askedForPresets = true;
		void presets.ensure().catch(() => {});
	}
	const cell = drawn(wall);
	const rungs = cell?.plan?.qualities ?? [];
	const mine = cell?.playing ? cell.loop.owns(cell.playing.id) : false;
	const layout = wall.layout === null ? -1 : LAYOUTS.findIndex((one) => one.id === wall.layout);
	return {
		repeat: cell?.endBehaviour ?? null,
		shuffle: cell ? cell.ordering === 'shuffle' : null,
		loop_marks: !cell || !mine || cell.loop.a === null ? 0 : cell.loop.b === null ? 1 : 2,
		qualities: rungs.length > 1 ? rungs.map((rung) => rung.label) : [],
		quality:
			rungs.length > 1 && cell
				? rungs.findIndex((rung) => rung.url === (cell.quality?.url ?? cell.plan?.url))
				: null,
		timer: cell?.timerSeconds ?? null,
		every_cell: wall.everyCell,
		cell_held: cell ? cell.paused : null,
		cell_muted: cell ? cell.muted : null,
		layouts: LAYOUTS.map((one) => one.id),
		layout: layout < 0 ? null : layout,
		presets: presets.items.map((kept) => kept.name),
		cell_files: wall.cells.map((one) => one.playing?.id ?? null)
	};
}
